import math
import traceback
import json
import re
from contextlib import asynccontextmanager
import asyncio
 
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
 
load_dotenv()
 
# Configuration and service imports
from config import Config
from gl_matrix import fetch_gl_matrix
from destination_client import call_destination
from ai_core_client import ping_llm
 
# Our optimized modules
from classifier import extract_po_attributes_batch
from matcher import match_gl_local
# from corrections import check_correction, save_correction  # DISABLED: postgresql-db corrections lookup
 
S4_DESTINATION = Config.S4_DESTINATION
PO_ODATA_PATH  = "/sap/opu/odata/sap/ZFI_CDSC_OPEN_PO_WITH_TEXT_CDS/ZFI_CDSC_OPEN_PO_WITH_TEXT"
 
BATCH_SIZE = 10          # rows per LLM call
# changing for testing for now
MAX_PAGE_SIZE = 60     # upper bound for a single API page
 
 
async def _check_ai_core():
    try:
        reply = await ping_llm()
        print(f"✅ AI Core connection OK: {reply.strip()}")
    except Exception as e:
        print(f"⚠️ WARNING: AI Core not reachable at startup: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Pre-load GL Matrix and check the AI Core connection on startup."""
    try:
        fetch_gl_matrix()
        print("✅ GL Matrix successfully pre-cached on startup.")
    except Exception as e:
        print(f"⚠️ WARNING: Could not pre-load GL Matrix during startup: {e}")

    app.state.ai_check_task = asyncio.create_task(_check_ai_core())  # don't block startup
    yield
 
app = FastAPI(title="PO AI Prediction Service", lifespan=lifespan)
 
# --- CORS Middleware ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
 
 
@app.get("/health")
def health():
    from gl_matrix import _GL_MATRIX_CACHE
    return {
        "status": "ok",
        "gl_matrix_loaded": _GL_MATRIX_CACHE is not None,
        "gl_matrix_rows": len(_GL_MATRIX_CACHE) if _GL_MATRIX_CACHE else 0
    }
 
 
@app.get("/fetch-po-predicted")
async def fetch_po_predicted(
    page_size: int = Query(10, ge=1, le=MAX_PAGE_SIZE, description="Rows per page"),
    company_codes: str = Query(..., description="Comma-separated company codes from the company-code service"),
    after_company: str | None = Query(None, pattern=r"^[A-Za-z0-9]{1,20}$"),
    after_doc: str | None = Query(None, pattern=r"^[A-Za-z0-9]{1,20}$"),
    after_item: str | None = Query(None, pattern=r"^[A-Za-z0-9]{1,20}$")
    # creation_date: str = Query("2025-04-16", pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD"),
):
    """Fetches one page of open PO rows from S/4HANA, extracts taxonomy via LLM, and matches GL locally."""
 
    codes = list(dict.fromkeys(code.strip() for code in company_codes.split(",")))
    if not codes or any(not re.fullmatch(r"[A-Za-z0-9]{1,4}", code) for code in codes):
        raise HTTPException(status_code=422, detail="Invalid company_codes parameter")
    odata_filter = "(" + " or ".join(f"CompanyCode eq '{code}'" for code in codes) + ")"

    cursor = (after_company, after_doc, after_item)
    if any(cursor) and not all(cursor):
        raise HTTPException(status_code=422, detail="Cursor needs after_company, after_doc and after_item together")
    first_call = not all(cursor)

    if not first_call:
        c, d, i = cursor
        odata_filter += (
            f" and (CompanyCode gt '{c}'"
            f" or (CompanyCode eq '{c}' and PurchasingDocument gt '{d}')"
            f" or (CompanyCode eq '{c}' and PurchasingDocument eq '{d}' and Item gt '{i}'))"
        )
 
    # 1. Fetch one page of PO rows via BTP Destination Service
    try:

        params={
            "$filter": odata_filter,
            "$orderby": "CompanyCode,PurchasingDocument,Item",   # stable order so pages don't overlap
            "$top": str(page_size),
            "$format": "json",
            "sap-language": "EN",
        }

        if first_call:
            params["$inlinecount"] = "allpages"

        print(f"📡 Fetching next rows (cursor: {cursor})(size {page_size}) from S/4HANA via Destination...")
        resp = call_destination(
            destination_name=S4_DESTINATION,
            path=PO_ODATA_PATH,
            method="GET",
            params=params,
            verify_ssl=False,
        )

        # "$orderby": "PurchasingDocument,Item",   # stable order so pages don't overlap

        print(f"🔗 URL: {resp.request.url}")
        if not resp.ok:
            print(f"❌ S/4 status {resp.status_code}: {resp.text[:1000]}")
        resp.raise_for_status()
        data = resp.json()["d"]
        po_rows = data["results"]
        
        total = int(data["__count"]) if first_call and "__count" in data else None

        print(f"✅ Fetched {len(po_rows)} of {total} PO rows from S/4HANA (open at start: {total}).")

        if po_rows:
            print("📦 First PO record (all fields):")
            print(json.dumps(po_rows[0], indent=2, ensure_ascii=False))
        else:
            print("⚠️ No PO rows returned")
        
        # if po_rows:
        #     print("📦 All PO Fields:")
        #     for idx, po in enumerate(po_rows, 1):
        #         print(f"--- PO Record {idx} ---")
        #         print(json.dumps(po, indent=4, ensure_ascii=False))
        # else:
        #     print("⚠️ No PO rows returned")

    except Exception as e:
        print(f"❌ S/4HANA Fetch failed: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"S4 Fetch Error: {str(e)}")
 
    # 2. Retrieve Cached GL Matrix Rulebook
    try:
        gl_matrix = fetch_gl_matrix()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"GL Matrix Access Error: {str(e)}")

    # 3a. Run the LLM extraction for all batches in parallel
    MAX_PARALLEL_LLM_CALLS = 3
    semaphore = asyncio.Semaphore(MAX_PARALLEL_LLM_CALLS)

    async def classify_batch(batch_num, batch):
        async with semaphore:           # waits here if 3 calls are already running
            print(f"📦 Classifying batch {batch_num}...")
            return await extract_po_attributes_batch(batch)

    batches = [po_rows[i : i + BATCH_SIZE] for i in range(0, len(po_rows), BATCH_SIZE)]
    batch_results = await asyncio.gather(
        *(classify_batch(n + 1, b) for n, b in enumerate(batches)),
        return_exceptions=True
    )

    # Turn failures into empty answers, so those rows get a blank GL code
    clean_results = []
    for n, res in enumerate(batch_results, start=1):
        if isinstance(res, Exception):
            print(f"❌ Batch {n} failed, its rows will have a blank GL: {res!r}")
            clean_results.append([])
        else:
            clean_results.append(res or [])
    batch_results = clean_results

    # If EVERY batch failed, something is badly wrong (AI Core down, bad credentials),
    # so fail the page instead of posting a page full of blanks
    if batches and all(len(r) == 0 for r in batch_results):
        raise HTTPException(status_code=502, detail="LLM failed for every batch on this page")

    # 3b. Build one taxonomy entry per PO row, in the same order as po_rows
    taxonomy_per_row = []
    for batch_num, (batch, extracted) in enumerate(zip(batches, batch_results), start=1):
        # Look up answers by the index the LLM gave (as text, in case it returns "3" instead of 3)
        by_index = {str(t["index"]): t for t in extracted if t.get("index") is not None}

        # Only trust position if the LLM gave no indexes at all AND returned one answer per row
        use_position = not by_index and len(extracted) == len(batch)

        for pos in range(len(batch)):
            if by_index:
                tax = by_index.get(str(pos + 1), {})
            elif use_position:
                tax = extracted[pos]
            else:
                tax = {}

            if not tax:
                print(f"⚠️ Batch {batch_num}: no LLM answer for row {pos + 1}; leaving it empty")
            taxonomy_per_row.append(tax)

    # 3c. Local GL matching (fast, no waiting needed)
    all_results = []
    for idx, r in enumerate(po_rows):
        actual_gl = str(r.get("GLAccount", "")).strip()
        tax_match = taxonomy_per_row[idx]

        match_res = match_gl_local(r, tax_match, gl_matrix) or {}
        predicted_gl = str(match_res.get("zgl_account") or "").strip()

        # Determine the Match status
        if not predicted_gl:
            match_status = "Manual"
        elif actual_gl == predicted_gl:
            match_status = "Match"
        else:
            match_status = "Mismatch"

        status = "Pending"

        all_results.append({
            "PurchasingDocument": r.get("PurchasingDocument", ""),
            "PurchasingOrg": r.get("PurchasingOrg", ""),
            "Item": r.get("Item", ""),
            "CreationDate": r.get("CreationDate", ""),
            "LastChangedOn": r.get("LastChangedOn", ""),
            "ShortText": r.get("ShortText", ""),
            "GLAccount": actual_gl,
            "TotalValue": r.get("TotalValue", 0),
            "Currency": r.get("Currency", ""),
            "LocalValue": r.get("LocalValue", ""),
            "WBSElement": r.get("WBSElement", ""),
            "CompanyCode": r.get("CompanyCode", ""),
            "Project_Type": r.get("Project_Type", ""),
            "Ownership_Type": r.get("Ownership_Type", ""),
            "POItemText": r.get("POItemText", ""),
            "ZLTKeyword": tax_match.get("zlt_keyword", ""),
            "ZApplication": tax_match.get("zapplication", ""),
            "ZLicenceType": tax_match.get("zlicence_type", ""),

            "AIPredictedGL": predicted_gl,
            "AIPredictedGLDesc": tax_match.get("zapplication", "") or tax_match.get("zlt_keyword", ""),
            "AIReasoning": match_res.get("AIReasoning", ""),
            "Match": match_status,
            "Status": status,
        })
    
    last = po_rows[-1] if po_rows else None
    next_cursor = (
        {"company": last["CompanyCode"], "doc": last["PurchasingDocument"], "item": last["Item"]}
        if last and len(po_rows) == page_size else None
    )

    return {
        "results": all_results,
        "total": total,              # only filled on the first call
        "page_size": page_size,
        "has_more": next_cursor is not None,
        "next_cursor": next_cursor,
    }
 
# @app.post("/save-correction")
# async def save_correction_endpoint(payload: dict):
#     # DISABLED: postgresql-db corrections. Uncomment and restore the import above to re-enable.
#     po_shorttext = str(payload.get("po_shorttext", "")).strip()
#     corrected_gl = str(payload.get("corrected_gl", "")).strip()
#
#     if not po_shorttext or not corrected_gl:
#         raise HTTPException(status_code=400, detail="po_shorttext and corrected_gl are required")
#
#     try:
#         save_correction(po_shorttext, corrected_gl)
#     except Exception as e:
#         print(f"❌ Save correction failed: {traceback.format_exc()}")
#         raise HTTPException(status_code=500, detail=f"Save Correction Error: {str(e)}")
#
#     return {"status": "saved", "po_shorttext": po_shorttext, "corrected_gl": corrected_gl}
