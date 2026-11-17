import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

TAX_FIELDS = ("zlt_keyword", "zapplication", "zlicence_type")

_VALUE_RE = re.compile(r"^(>=|=>|<=|=<|>|<|=)?(\d+(?:\.\d+)?)$")


def _norm(s: Any) -> str:
    if s is None:
        return ""
    raw = str(s).strip().upper()
    raw = re.sub(r"\s*/\s*", " / ", raw)
    return re.sub(r"\s+", " ", raw)


def _to_float(v: Any) -> float:
    try:
        cleaned = re.sub(r"[^\d.-]", "", str(v))
        return float(cleaned) if cleaned else 0.0
    except (ValueError, TypeError):
        return 0.0


def _value_ok(cond: Any, val: float) -> bool:
    """Check a matrix range like '>0', '<2000', '=>2000' against the value."""
    cond = str(cond or "").replace(" ", "").replace(",", "")
    if not cond:
        return True                       # no range on this rule
    m = _VALUE_RE.match(cond)
    if not m:
        logger.warning("Unrecognised value range in matrix: %r", cond)
        return False
    op, num = m.group(1) or "=", float(m.group(2))
    if op in (">=", "=>"):
        return val >= num
    if op in ("<=", "=<"):
        return val <= num
    if op == ">":
        return val >= num if num == 0 else val > num   # zero-value POs may match '>0' (kept from old code)
    if op == "<":
        return val < num
    return val == num


def _cell_ok(rule_cell: str, actual: str) -> bool:
    """Blank in the matrix = don't care. Filled = must match exactly."""
    return not rule_cell or rule_cell == actual


def _gl_key(gl: str):
    stripped = gl.lstrip("0")
    return (len(stripped), stripped)      # numeric order, even if lengths differ


def _rule_gl(row: dict) -> str:
    return str(row.get("G/L Account") or row.get("zgl_account") or row.get("GLAccount") or "").strip()


def _gls(rows: list) -> set:
    return {g for g in map(_rule_gl, rows) if g}


def _manual(reason: str) -> dict:
    return {"zgl_account": "", "AIConfidence": "LOW", "AIReasoning": reason}


def _closest(actual: str, options: set):
    """Option sharing the most words with `actual`, e.g. 'HARDWARE / RENOVATE' -> 'HARDWARE'.
    Returns None if nothing overlaps or two options tie."""
    words = lambda s: {w.strip() for w in s.split("/")} - {""}
    scores = {o: len(words(o) & words(actual)) for o in options}
    top = max(scores.values(), default=0)
    best = [o for o, s in scores.items() if s == top]
    return best[0] if top > 0 and len(best) == 1 else None


def match_gl_local(item_data: dict, extracted_tax: dict, gl_matrix: list) -> dict:
    p_type = _norm(item_data.get("Project_Type"))
    ownership = _norm(item_data.get("Ownership_Type"))
    tax = {f: _norm(extracted_tax.get(f)) for f in TAX_FIELDS}

    # The value range applies to LocalValue only
    raw_val = item_data.get("LocalValue")
    if raw_val is None or str(raw_val).strip() == "":
        return _manual("LocalValue missing, cannot check value range.")
    val = _to_float(raw_val)
    scope = f"ProjectType='{p_type}', Ownership='{ownership}', LocalValue={val}"

    # Step 1: rules that fit project type, ownership and value
    candidates = [
        row for row in gl_matrix
        if _cell_ok(_norm(row.get("zproj_type") or row.get("ProjectType")), p_type)
        and _cell_ok(_norm(row.get("zownership") or row.get("Ownership")), ownership)
        and _value_ok(row.get("zvalue") or row.get("POValue"), val)
    ]
    if not candidates:
        return _manual(f"No rule for {scope}")

    # Step 2: narrow field by field, only while the remaining rules give different GLs
    stuck = ""
    for f in TAX_FIELDS:
        if len(_gls(candidates)) <= 1:
            break
        values = {_norm(r.get(f)) for r in candidates}
        if len(values) == 1:
            continue                                   # matrix leaves only one option here
        choice = tax[f] if tax[f] in values else _closest(tax[f], values)
        if choice is None:
            stuck = f
            break
        candidates = [r for r in candidates if _norm(r.get(f)) == choice]

    gls = _gls(candidates)
    if not gls:
        return _manual(f"No usable rule for {scope}")
    if stuck:
        allowed = sorted({_norm(r.get(stuck)) or "(blank)" for r in candidates})
        return _manual(f"Cannot decide {stuck} for {scope}: text gave '{tax[stuck]}', matrix allows {allowed}")

    return {
        "zgl_account": min(gls, key=_gl_key),          # still several -> lowest GL number
        "AIConfidence": str(extracted_tax.get("AIConfidence") or "MEDIUM").upper(),
        "AIReasoning": f"Matched rule. {extracted_tax.get('AIReasoning', '')}".strip(),
    }


# import re
# from typing import Dict, List, Optional

# def match_gl_local(item_data: Dict, extracted_tax: Dict, gl_matrix: List[Dict]) -> Dict:
#     """
#     Evaluates extracted LLM taxonomy against the complete cached GL Matrix.
#     Executes Step 3 of the rulebook with programmatic scoring.
    
#     Args:
#         item_data: Raw PO item dict from S/4HANA (Project_Type, Ownership_Type, TotalValue)
#         extracted_tax: Extracted parameters from classifier.py (zlt_keyword, zapplication, zlicence_type)
#         gl_matrix: The array of valid rules loaded from your matrix spreadsheet or DB.
#     """

#     # 1. Normalize S/4HANA transactional attributes for robust comparisons
#     p_type = str(item_data.get("Project_Type", "")).strip().upper()
#     ownership = str(item_data.get("Ownership_Type", "")).strip().upper()

#     print(f"p_type: {p_type}, ownership: {ownership}")

#     try:
#         # Secure float cast to safeguard against unexpected string representations
#         total_val = float(item_data.get("TotalValue", 0))
#     except (ValueError, TypeError):
#         total_val = 0.0

#     # 2. Extract targeted LLM categories
#     kw = extracted_tax.get("zlt_keyword", "")
#     app = extracted_tax.get("zapplication", "")
#     lic = extracted_tax.get("zlicence_type", "")

#     print(f"kw: {kw}, app: {app}, lic: {lic}")

#     best_match: Optional[Dict] = None
#     highest_score = -1

#     # 3. Iterate through every rule row in your matrix to calculate a match score
#     for row in gl_matrix:
#         score = 0
        
#         # Exact Taxonomy Matching (Weight: 2 points each for core categorization)
#         if row.get("zlt_keyword", "") == kw: score += 2
#         if row.get("zapplication", "") == app: score += 2
#         if row.get("zlicence_type", "") == lic: score += 2
        
#         # Fuzzy Project Type Match (Weight: 1 point)
#         # Handles "Non ERN" vs "NON ERN" mapping cleanups
#         if str(row.get("zproj_type", "")).strip().upper() == p_type: 
#             score += 1
            
#         # Fuzzy Ownership Type Match (Weight: 1 point)
#         # Handles "NCS-Owned" vs "NCS-OWNED" mapping cleanups
#         if str(row.get("zownership", "")).strip().upper() == ownership: 
#             score += 1

#         # 4. Evaluate Financial Conditional Bounds
#         # (=>2000 means >= 2000, <2000 means < 2000, >0 means > 0)
#         zval_cond = str(row.get("zvalue", "")).strip().replace(" ", "")
#         value_matched = False
        
#         # a bad value in the matrix (e.g. ">=" with no number) used to raise here
#         # and fail the whole request - just skip that row instead
#         num_txt = re.sub(r'[^\d.]', '', zval_cond)
#         try:
#             num = float(num_txt) if num_txt else None
#         except ValueError:
#             num = None

#         if not zval_cond:
#             value_matched = True  # Blank value cell acts as a catch-all condition
#         elif num is None:
#             continue
#         elif "=>" in zval_cond or ">=" in zval_cond:
#             if total_val >= num: value_matched = True
#         elif "<" in zval_cond:
#             if total_val < num: value_matched = True
#         elif ">" in zval_cond:
#             if total_val > num: value_matched = True

#         if value_matched: 
#             score += 1
#         else: 
#             # If the value threshold rule is broken, instantly disqualify this row!
#             continue 

#         # 5. Keep track of the row with the tightest matching alignment
#         if score > highest_score:
#             highest_score = score
#             best_match = row

#     # 6. Apply strict confidence filtering thresholds based on matching score bounds (Max: 8)
#     # 3 categories * 2 pts + 2 fields * 1 pt + 1 value cond = 8 total max points
#     if best_match and highest_score >= 5:
#         # Extract the fundamental text context snippet for audit logs
#         extraction_reason = extracted_tax.get("AIReasoning", "")
        
#         return {
#             "zgl_account": str(best_match.get("zgl_account", "")),
#             "AIConfidence": "HIGH" if highest_score >= 7 else "MEDIUM",
#             "AIReasoning": f"Programmatic Match score {highest_score}/9. LLM Extraction Analysis: {extraction_reason}"
#         }

#     # Fallback default if matrix constraints failed to intersect reliably
#     return {
#         "zgl_account": "",
#         "AIConfidence": "LOW",
#         "AIReasoning": f"No structural matching records detected in GL rule matrix for categories (kw='{kw}', app='{app}', lic='{lic}')."
#     }