const cds = require("@sap/cds");
const axios = require("axios");
const { randomUUID } = require("crypto");
const { executeHttpRequest } = require('@sap-cloud-sdk/http-client'); // Import Cloud SDK
 
const AI_SERVICE_URL = process.env.AI_SERVICE_URL || "http://localhost:8000";
 
const S4_DESTINATION = process.env.S4_DESTINATION;

// Send the PO item long text to S/4 only once the write service has the field,
// otherwise S/4 rejects the whole save. Set SEND_PO_LONG_TEXT=true after the ABAP change.
const SEND_PO_LONG_TEXT = String(process.env.SEND_PO_LONG_TEXT || "").toLowerCase() === "true";
const PO_LONG_TEXT_MAX = 500;
 
if (!S4_DESTINATION) {
  throw new Error("S4_DESTINATION is not configured");
}
 
module.exports = cds.service.impl(async function () {
 
  const aiPropReadSrv = await cds.connect.to('ZFI_CDSC_OPEN_PO_AI_PROP_CDS');
  const s4WriteSrv = await cds.connect.to("ZFI_GL_PO_AI_PROP_SRV");
  const companyReadSrv = await cds.connect.to("ZFI_CDSC_PROJ_MAR_CCFY_CDS");

  console.log('aiPropReadSrv ',aiPropReadSrv);
  console.log('s4writeSrv', s4WriteSrv);

  function convertToddmmyyyy(yyyymmdd) {
    // Convert input to string in case it's a number
    const dateStr = String(yyyymmdd);
    
    // Validate format (must be 8 digits)
    if (!/^\d{8}$/.test(dateStr)) {
      throw new Error('Invalid date format. Expected yyyymmdd (8 digits).');
    }
    
    // Extract year, month, day
    const year = dateStr.slice(0, 4);
    const month = dateStr.slice(4, 6);
    const day = dateStr.slice(6, 8);
    
    // Return in dd-mm-yyyy format
    return `${year}-${month}-${day}`;
  }

  const {
    ZFI_CDSC_OPEN_PO_AI_PROP
  } = aiPropReadSrv.entities;

  const { POGLBulkUpdateSet } = s4WriteSrv.entities;

  this.on("READ", "POItem", async (req) => {
    try {
      const aiData = await aiPropReadSrv.run(req.query);

      console.log("[READ POItem] Rows returned:", aiData.length);
      return aiData;

    } catch (e) {
      console.error("[READ POItem] Failed:", e.message);
      return req.reject(502, `Failed to read POItem from S/4HANA: ${e.message}`);
    }
  });
  
  const PAGE_SIZE = 50;
  // const TEST_MAX_ROWS = 15;
  // const PAGE_SIZE = TEST_MAX_ROWS || 50;

  async function getCompanyCodes() {
    const entity = companyReadSrv.entities.ZFI_CDSC_PROJ_MAR_CCFY;
    const pageSize = 1000;
    const codes = new Set();
    for (let offset = 0; ; offset += pageSize) {
      const rows = await companyReadSrv.run(
        cds.ql.SELECT.from(entity).columns("CompanyCode").orderBy("CompanyCode").limit(pageSize, offset)
      );
      const countBeforePage = codes.size;
      for (const row of rows) {
        const code = String(row.CompanyCode || "").trim();
        if (!/^[A-Za-z0-9]{1,4}$/.test(code)) {
          throw new Error("Company-code service returned an invalid company code.");
        }
        codes.add(code);
      }
      if (rows.length === pageSize && codes.size === countBeforePage) {
        throw new Error("Company-code service did not advance to the next page.");
      }
      if (rows.length < pageSize) break;
    }
    return [...codes];
  }

  const toBulkItem = (r, companyCode) => {

    const today = new Date();
    const currentTime = 
        String(today.getHours()).padStart(2, "0") + ':' +
        String(today.getMinutes()).padStart(2, "0") + ':' +
        String(today.getSeconds()).padStart(2, "0");
    const todayISO =
      today.getFullYear() +
      "-" +
      String(today.getMonth() + 1).padStart(2, "0") +
      "-" +
      String(today.getDate()).padStart(2, "0");

    const todayCompact =
        today.getFullYear().toString() +
        String(today.getMonth() + 1).padStart(2, "0") +
        String(today.getDate()).padStart(2, "0");

    
    const item = {
        EBELN: r.PurchasingDocument || "",
        EBELP: r.Item || "",
        EKORG: r.PurchasingOrg || "",
        BUKRS: companyCode,
        ZPROJ_TYPE: r.Project_Type || "",
        ZOWNERSHIP: r.Ownership_Type || "",
        ZLT_KEYWORD: r.ZLTKeyword || "",
        ZAPPLICATION: r.ZApplication || "",
        ZLICENCE_TYPE: r.ZLicenceType || "",
        ZPO_CURR: r.Currency || "",
        ZPO_VALUE: String(Number(r.TotalValue) || 0),
        ZWBS_ELEMENT: r.WBSElement || "", 
        ZGL_ACCT: r.GLAccount || "",
        ZPROP_GL_ACCT: String(r.AIPredictedGL ?? "").trim(),        
        TXZ01: r.ShortText || "",
        ZRUNDATE: todayISO || "",
        ZCREDATE: convertToddmmyyyy(r.CreationDate) || "",
        ZCHGDATE: convertToddmmyyyy(r.LastChangedOn) || "",
        ZRUNTIME: currentTime
    };
    if (SEND_PO_LONG_TEXT) {
      item.ZPO_ITEM_TEXT = String(r.POItemText || "").replace(/\s+/g, " ").trim().slice(0, PO_LONG_TEXT_MAX);
    }
    return item;
  }
  
  async function postBulkUpdate(items, jobId, page) {
    const payload = { RequestId: `REQ${Date.now()}`, items };
    console.log(`[Refresh ${jobId}] S/4 POST page ${page} payload:`, JSON.stringify(payload));
    const result = await executeHttpRequest(
      { destinationName: S4_DESTINATION },
      {
        method: "POST",
        url: "/sap/opu/odata/sap/ZFI_GL_PO_AI_PROP_SRV/POGLBulkUpdateSet",
        headers: { "Content-Type": "application/json" },
        data: payload,
      },
      { fetchCsrfToken: true }
    );
    console.log(`[Refresh ${jobId}] S/4 POST page ${page} response:`,
      JSON.stringify({ status: result.status, data: result.data }).slice(0, 2000));
    return result;
  }

  const refreshJobs = new Map();
  let activeRefresh = null;

  function refreshStatus(job) {
    return {
      jobId: job.jobId,
      state: job.state,
      page: job.page,
      totalRows: job.totalRows,
      totalPosted: job.totalPosted,
      message: job.message
    };
  }

  async function runRefresh(job) {
    job.state = "RUNNING";
    const companyCodes = await getCompanyCodes();
    console.log(`[Refresh ${job.jobId}] Company codes:`, companyCodes);
    if (companyCodes.length === 0) {
      job.message = "No company codes returned; nothing to refresh.";
      return;
    }
    const allowedCompanyCodes = new Set(companyCodes);
    
    let cursor = null;
    let totalRows = null;
    let page = 0;
    while (true) {
      job.page = ++page;

      // STEP 1: get the next batch after the cursor from Python
      let response;
      try {
        response = await axios.get(`${AI_SERVICE_URL}/fetch-po-predicted`, {
          params: {
            page_size: PAGE_SIZE,
            company_codes: companyCodes.join(","),
            ...(cursor && { after_company: cursor.company, after_doc: cursor.doc, after_item: cursor.item }),
          },
          timeout: 120000,
        });
      } catch (error) {
        throw new Error(`AI service failed on page ${page}: ${error.response?.status || error.message}`);
      }

      if (totalRows === null) {
        totalRows = response.data.total;
        job.totalRows = totalRows;
        console.log(`[Refresh ${job.jobId}] Total open POs at start: ${totalRows}`);
      }

      const rows = response.data.results || [];
      if (rows.length === 0) break;

      if (rows.some((row) => !allowedCompanyCodes.has(row.CompanyCode))) {
        throw new Error("AI service returned PO items outside the company-code list.");
      }

      // STEP 2: post to S/4 (your existing try/catch block, unchanged)
      try {
        const items = rows.map((row) => toBulkItem(row, row.CompanyCode));
        await postBulkUpdate(items, job.jobId, page);
      } catch (e) {
        const detail = e.response?.data || e.reason?.response?.body || e.message;
        console.error(`[Refresh ${job.jobId}] S/4 POST failed on page ${page}:`,
          JSON.stringify({ status: e.response?.status, detail }).slice(0, 2000));
        throw new Error(`S/4 update failed on page ${page}: ${typeof detail === "string" ? detail : JSON.stringify(detail).slice(0, 300)}`);
      }
      job.totalPosted += rows.length;
      job.message = `Page ${page} posted; ${job.totalPosted} of ${job.totalRows} items completed.`;
      console.log(`[Refresh ${job.jobId}] ${job.message}`);

      // STEP 3: move the cursor forward
      const next = response.data.next_cursor;
      if (!next) break;
      if (cursor && JSON.stringify(next) === JSON.stringify(cursor)) {
        throw new Error("Cursor did not advance; stopping to avoid a loop.");
      }
      cursor = next;
    }

    job.message = `${job.totalPosted} PO items refreshed.`;
  }

  this.on("actRefreshPOData", () => {
    if (activeRefresh) return refreshStatus(activeRefresh);

    const job = {
      jobId: randomUUID(), state: "QUEUED", page: 0,
      totalRows: 0, totalPosted: 0, message: "Refresh queued."
    };
    refreshJobs.set(job.jobId, job);
    activeRefresh = job;

    cds.spawn({ user: cds.User.privileged }, async () => {
      try {
        await runRefresh(job);
        job.state = "COMPLETED";
      } catch (error) {
        job.state = "FAILED";
        job.message = error.message;
        console.error(`[Refresh ${job.jobId}] Failed: ${error.message}`);
      } finally {
        activeRefresh = null;
        setTimeout(() => refreshJobs.delete(job.jobId), 24 * 60 * 60 * 1000).unref();
      }
    });
    return refreshStatus(job);
  });

  this.on("getRefreshStatus", (req) => {
    const job = refreshJobs.get(req.data.jobId);
    if (!job) return req.reject(404, "Refresh job not found or expired.");
    return refreshStatus(job);
  });

});