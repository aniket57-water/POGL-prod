const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

test("PO reads stay independent; duplicate refresh clicks share one job and post company codes", async () => {
  const handlers = {};
  const posts = [];
  let companyReads = 0;
  let poReads = 0;

  const cds = {
    service: { impl: (implementation) => implementation },
    connect: { to: async (name) => {
      if (name === "ZFI_CDSC_PROJ_MAR_CCFY_CDS") return {
        entities: { ZFI_CDSC_PROJ_MAR_CCFY: {} },
        run: async () => { companyReads++; return [{ CompanyCode: "1010" }, { CompanyCode: "1020" }]; }
      };
      if (name === "ZFI_CDSC_OPEN_PO_AI_PROP_CDS") return {
        entities: { ZFI_CDSC_OPEN_PO_AI_PROP: {} },
        run: async () => { poReads++; return [{ CompanyCode: "1020" }]; }
      };
      return { entities: { POGLBulkUpdateSet: {} } };
    } },
    ql: { SELECT: { from: () => ({
      columns() { return this; }, orderBy() { return this; }, limit() { return this; }
    }) } },
    User: { privileged: {} },
    spawn: (_options, work) => { setImmediate(work); }
  };
  const axios = { get: async () => ({ data: {
    total: 1, has_more: false,
    results: [{
      CompanyCode: "1020", PurchasingDocument: "4500000001", Item: "00010",
      CreationDate: "20261002", LastChangedOn: "20261002"
    }]
  } }) };
  const source = fs.readFileSync(path.join(__dirname, "..", "srv", "pogl-service.js"), "utf8");
  const sandbox = {
    module: { exports: {} },
    require: (name) => {
      if (name === "@sap/cds") return cds;
      if (name === "axios") return axios;
      if (name === "@sap-cloud-sdk/http-client") return {
        executeHttpRequest: async (_destination, request) => {
          posts.push(request.data);
          return { status: 200, data: { ok: true } };
        }
      };
      return require(name);
    },
    process: { env: { S4_DESTINATION: "TEST", AI_SERVICE_URL: "http://localhost:8000" } },
    console: { log() {}, error() {} },
    setImmediate, setTimeout, Date, String, Number, Set, Map
  };
  vm.runInNewContext(source, sandbox, { filename: "pogl-service.js" });
  await sandbox.module.exports.call({ on: (event, entity, handler) => {
    handlers[entity && typeof entity === "string" ? `${event}:${entity}` : event] = handler || entity;
  } });

  await handlers["READ:POItem"]({ query: { SELECT: {} } });
  assert.equal(poReads, 1);
  assert.equal(companyReads, 0);

  const first = handlers.actRefreshPOData();
  const duplicate = handlers.actRefreshPOData();
  assert.equal(first.jobId, duplicate.jobId);
  for (let attempt = 0; attempt < 20; attempt++) {
    const status = handlers.getRefreshStatus({ data: { jobId: first.jobId } });
    if (status.state === "COMPLETED") break;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  const finished = handlers.getRefreshStatus({ data: { jobId: first.jobId } });
  assert.equal(finished.state, "COMPLETED");
  assert.equal(finished.totalPosted, 1);
  assert.equal(companyReads, 1);
  assert.equal(posts.length, 1);
  assert.equal(posts[0].items[0].BUKRS, "1020");
});
