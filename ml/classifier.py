import json
import logging
import re
from typing import Dict, List, Optional

from ai_core_client import call_sap_llm

logger = logging.getLogger(__name__)

# Exact allowed values as per ZMFI_POGL_MATRIX table
ALLOWED = {
    "zlt_keyword": ["MAINT_SUPPORT", "PROF_SERVICE"],
    "zapplication": ["SOFTWARE", "HARDWARE", "SOFTWARE / HARDWARE", "HARDWARE / RENOVATE"],
    "zlicence_type": ["PERPETUAL", "TERM / SUB"],
}


def _norm_str(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"\s*/\s*", " / ", str(val).strip().upper())


def _validate_code(field: str, value: Optional[str]) -> str:
    """Return the canonical allowed value, or "" if the LLM returned anything else."""
    norm = _norm_str(value)
    for canonical in ALLOWED[field]:
        if _norm_str(canonical) == norm:
            return canonical
    return ""


def _sanitize(raw: Dict, index: int) -> Dict:
    kw = _validate_code("zlt_keyword", raw.get("zlt_keyword"))
    app = _validate_code("zapplication", raw.get("zapplication"))
    lic = _validate_code("zlicence_type", raw.get("zlicence_type"))

    # Business rules enforced in code, whatever the LLM returned:
    # 1. application is only used when there is no keyword
    if kw:
        app = ""
    # 2. licence type only for PROF_SERVICE, or for no keyword + SOFTWARE
    if not (kw == "PROF_SERVICE" or (kw == "" and app == "SOFTWARE")):
        lic = ""

    return {
        "index": index,
        "zlt_keyword": kw,
        "zapplication": app,
        "zlicence_type": lic,
        "AIConfidence": str(raw.get("AIConfidence") or "LOW").upper(),
        "AIReasoning": str(raw.get("AIReasoning") or ""),
    }


SYSTEM_PROMPT = """You are an SAP Financial Accounting classification expert.
For each purchase order line item you receive:
POItemText: purchase order item long text
ShortText: purchase order item short text
Classify each item into zlt_keyword, zapplication and zlicence_type by following the steps below in order.

GENERAL RULES
- Interpret the meaning of the text, not just exact words. Plurals, tenses, abbreviations, spelling variations and hyphenation all count ("man-days", "migrating", "customised", "supported").
- STEP 1 uses POItemText ONLY. Steps 2 and 3 use POItemText first; use ShortText only if POItemText is empty or gives no evidence for that step.
- MIXED QUOTES: if the text lists several separately priced components of different kinds (for example software licences AND hardware AND services in one text), it cannot be one category. Return "" for all three fields with AIConfidence "LOW".

STEP 1 - zlt_keyword
Allowed values: "PROF_SERVICE", "MAINT_SUPPORT", "". If POItemText is empty, return "".
"PROF_SERVICE": professional-services or project work: development cost, mandays, configuration, migration, design, solutioning, upgrade, enhancements, implementation, integration, customization, testing, professional service, PS.
"MAINT_SUPPORT": maintenance or support bought as a service or contract: maintenance contracts, support agreements, support SLAs, technical support, support renewals.
"": neither applies. A warranty that simply comes with a product does not count. Words such as supply, installation or labour do not count on their own.
If both groups appear, use "MAINT_SUPPORT".

STEP 2 - zapplication
Evaluate ONLY when zlt_keyword is "". If zlt_keyword is "PROF_SERVICE" or "MAINT_SUPPORT", zapplication MUST be "".
Allowed values:
"SOFTWARE": software applications, platforms and tools, SaaS, security or analytics services and subscriptions, licences of every kind (perpetual AND term-based).
"HARDWARE": physical equipment and components: servers, routers, switches, firewalls, cables, patch cords, fibre, modules, power supplies, memory, laptops, notebooks, tablets, iPads, monitors.
"SOFTWARE / HARDWARE": one item that bundles equipment and software as a single offering.
"HARDWARE / RENOVATE": equipment or infrastructure together with renovation, civil or fit-out works.
"": purely a service (labour, consulting, training, insurance), or completely opaque.
Use your knowledge of well-known products and part-number families (for example Cisco Catalyst C9xxx switches, FortiGate firewalls and Dell Latitude laptops are hardware; FortiGuard, Cisco DNA licences, Splunk and Microsoft Office are software). Suffixes such as -1Y, -3Y, -5Y, LIC, SUBS or DNA indicate a licence. When you rely on recognition rather than the text, set AIConfidence to "MEDIUM" or "LOW".

STEP 3 - zlicence_type
Evaluate ONLY when zlt_keyword is "PROF_SERVICE", or when zlt_keyword is "" AND zapplication is "SOFTWARE". Otherwise it MUST be "".
Allowed values: "PERPETUAL", "TERM / SUB", "".
When zlt_keyword is "":
"PERPETUAL": perpetual, permanent or owned-outright licence, no expiry.
"TERM / SUB": subscription, SaaS, renewal, time-limited, annual / monthly / multi-year, a stated period or date range, "1 yr", codes ending -1Y -3Y -5Y.
Return "" only when the text gives no cue at all. Do not guess.
When zlt_keyword is "PROF_SERVICE" you MUST choose one, because the accounting rules need it. Here the licence type describes the nature of the service cost:
"PERPETUAL" (capitalised, one-off): project work that sets up or builds something lasting: implementation, setup, installation, development, migration, configuration, design, integration, testing before delivery, fixed-price deliverables, labour on purchased equipment, work for a perpetual licence.
"TERM / SUB" (expensed, running cost): a service delivered over a period: monthly, annual or per-year services, resource for N months, retainers, services tied to a subscription, SaaS or term licence.
If it is still unclear, choose "PERPETUAL" and set AIConfidence "LOW".

EXAMPLES
POItemText: "Annual support SLA for F5 load balancer"
-> zlt_keyword: "MAINT_SUPPORT", zapplication: "", zlicence_type: ""
POItemText: "Renewal - Forticare Premium Support Plus 4-Hour Hardware Delivery Premium RMA Service. Period: 22 May 2025 - 11 Feb 2026"
-> zlt_keyword: "MAINT_SUPPORT", zapplication: "", zlicence_type: ""
POItemText: "Annual maintenance for perpetual software licence"
-> zlt_keyword: "MAINT_SUPPORT", zapplication: "", zlicence_type: ""
POItemText: "Cisco 48 port switch"
-> zlt_keyword: "", zapplication: "HARDWARE", zlicence_type: ""
POItemText: "Renewal - FortiGuard IPS Service. Period Coverage: 22 May 2025 - 11 Feb 2026"
-> zlt_keyword: "", zapplication: "SOFTWARE", zlicence_type: "TERM / SUB"
POItemText: "F5 BIG-IP perpetual software licence"
-> zlt_keyword: "", zapplication: "SOFTWARE", zlicence_type: "PERPETUAL"
POItemText: "Software and hardware bundle including server and application"
-> zlt_keyword: "", zapplication: "SOFTWARE / HARDWARE", zlicence_type: ""
POItemText: "Infrastructure renovation and equipment installation works"
-> zlt_keyword: "", zapplication: "HARDWARE / RENOVATE", zlicence_type: ""
POItemText: "Software implementation and configuration services"
-> zlt_keyword: "PROF_SERVICE", zapplication: "", zlicence_type: "PERPETUAL"
POItemText: "Professional Service a) Manpower and tools for laying 10x fiber patch cord b) patching and labelling *Exclude materials"
-> zlt_keyword: "PROF_SERVICE", zapplication: "", zlicence_type: "PERPETUAL"
POItemText: "Professional services for annual software subscription implementation"
-> zlt_keyword: "PROF_SERVICE", zapplication: "", zlicence_type: "TERM / SUB"
POItemText: "Professional service: on-site engineer, 12 months, monthly charge"
-> zlt_keyword: "PROF_SERVICE", zapplication: "", zlicence_type: "TERM / SUB"
POItemText: "Quote: Endpoint protection 52 lic; Microsoft Office 52 lic; Professional Service for Maintenance 14 months; Professional Service for One-Time Setup; Dell monitors 38 units; Dell laptops 52 units"
-> zlt_keyword: "", zapplication: "", zlicence_type: "" (mixed quote, AIConfidence "LOW")

OUTPUT REQUIREMENTS
Return valid JSON only, with a root key "classifications" containing exactly __N__ objects in input order.
Each object MUST contain exactly these fields:
index: integer
zlt_keyword: string
zapplication: string
zlicence_type: string
AIConfidence: "HIGH", "MEDIUM", or "LOW"
AIReasoning: one short sentence explaining the classification
AIConfidence must reflect the evidence in the input text.
Use empty strings for fields that must remain unclassified.
Do not include Markdown, comments, additional fields, or text outside the JSON.
Output structure:
{
"classifications": [
{
"index": 1,
"zlt_keyword": "",
"zapplication": "",
"zlicence_type": "",
"AIConfidence": "MEDIUM",
"AIReasoning": "The item text does not provide sufficient evidence for a more specific classification."
}
]
}
"""


async def extract_po_attributes_batch(items: List[Dict]) -> List[Dict]:
    if not items:
        return []

    payload = [
        {
            "index": i + 1,
            "POItemText": (item.get("POItemText") or item.get("LongText") or "").strip(),
            "ShortText": (item.get("ShortText") or "").strip(),
        }
        for i, item in enumerate(items)
    ]

    system_prompt = SYSTEM_PROMPT.replace("__N__", str(len(items)))
    user_prompt = f"Classify these {len(items)} PO items:\n" + json.dumps(payload, indent=2)

    try:
        raw_response = await call_sap_llm(system_prompt, user_prompt)
        classifications = json.loads(raw_response).get("classifications", [])
    except Exception as e:
        logger.exception("Error during LLM attribute extraction: %s", e)
        raise

    # Match answers to items by index, so one missing answer doesn't blank the whole batch
    by_index = {}
    for c in classifications:
        try:
            by_index[int(c.get("index"))] = c
        except (TypeError, ValueError, AttributeError):
            continue

    if len(by_index) != len(items):
        logger.warning("Sent %s items, got %s usable answers", len(items), len(by_index))

    no_answer = {"AIReasoning": "LLM returned no answer for this item"}
    return [_sanitize(by_index.get(i + 1, no_answer), i + 1) for i in range(len(items))]

# import json
# from typing import List, Dict
# from ai_core_client import call_sap_llm

# async def extract_po_attributes_batch(items: List[Dict]) -> List[Dict]:
#     """
#     Sends a batch of PO items to SAP AI Core to extract classification categories.
#     Does NOT accept or evaluate the GL Matrix.
    
#     Args:
#         items: List of raw PO dicts containing 'ShortText' and 'POItemText' (LongText)
        
#     Returns:
#         List of dicts containing the extracted parameters, mapped to their original order.
#     """

#     if not items:
#         return []

#     # Clean up and downsize input data before sending to minimize context bloat
#     formatted_items = [
#         {
#             "index": idx + 1,
#             "ShortText": item.get("ShortText", "").strip(),
#             "LongText": (item.get("POItemText") or item.get("LongText", "")).strip()
#         }
#         for idx, item in enumerate(items)
#     ]

#     system_prompt = f"""You are an SAP Financial Accounting text extraction expert.
# Analyze the provided JSON array of purchase order items and output a structured JSON response categorizing each item.

# RULES FOR EXTRACTION:

# 1. zlt_keyword:
#    - "MAINT_SUPPORT" if text contains words like: maintenance, support, warranty, annual maintenance, annual support.
#    - "PROF_SERVICE" if text contains words like: professional service, development, manpower, mandays, configuration, migration, implementation, testing.
#    - "" (empty string) if neither applies.

# 2. zapplication (Evaluate ONLY if zlt_keyword is an empty string. If zlt_keyword is found, this MUST be completely empty):
#    - "SOFTWARE" -> applications, platforms, licenses, SaaS, tools, DNA licenses.
#    - "HARDWARE" -> servers, routers, cables, modules, power supplies, memory, switches.
#    - "SOFTWARE / HARDWARE" -> bundles containing physical equipment with software.
#    - "HARDWARE / RENOVATE" -> infrastructure/hardware involving renovation or civil install works.
#    - "" (empty string) if zlt_keyword is not empty.

# 3. zlicence_type:
#    - If zlt_keyword is "PROF_SERVICE" OR if (zlt_keyword is "" and zapplication is "SOFTWARE" or "SOFTWARE / HARDWARE"):
#      * "PERPETUAL" -> one-time purchase, owned outright, no expiration.
#      * "TERM / SUB" -> recurring subscription, SaaS, annual/monthly license.
#    - "" (empty string) for all other scenarios.

# 4. If Ownership_Type is "LEASE" or "MANPOWER", return "" for all three fields.

# OUTPUT REQUIREMENT:
# You must return a valid JSON object containing a root key "classifications" holding an array with exactly {len(formatted_items)} elements. 
# Do not shift or skip indices. 

# Example expected layout:
# {{
#   "classifications": [
#     {{
#       "index": 1,
#       "zlt_keyword": "MAINT_SUPPORT",
#       "zapplication": "",
#       "zlicence_type": "",
#       "AIConfidence": "HIGH",
#       "AIReasoning": "Explicitly mentions annual maintenance support contract."
#     }}
#   ]
# }}"""

#     user_prompt = f"Analyze and classify these {len(formatted_items)} items:\n" + json.dumps(formatted_items, indent=2)

#     try:
#         # Call the direct REST client we verified earlier
#         raw_response = await call_sap_llm(system_prompt, user_prompt)
#         parsed_data = json.loads(raw_response)
#         classifications = parsed_data.get("classifications", [])
        
#         # Guard rail: Verify item alignment parity
#         if len(classifications) == len(items):
#             return classifications
            
#         print(f"[WARNING] Dimension mismatch. Sent {len(items)}, got {len(classifications)}. Using default fallback.")
#         return _get_default_batch_response(len(items), "Item count mismatch from LLM")

#     except Exception as e:
#         print(f"[ERROR] Classifier execution failed: {e}")
#         return _get_default_batch_response(len(items), f"Processing failure: {str(e)}")


# def _get_default_batch_response(count: int, error_msg: str) -> List[Dict]:
#     """Constructs uniform recovery shapes if the endpoint times out or drops frames."""
#     return [
#         {
#             "index": i + 1,
#             "zlt_keyword": "",
#             "zapplication": "",
#             "zlicence_type": "",
#             "AIConfidence": "LOW",
#             "AIReasoning": error_msg
#         }
#         for i in range(count)
#     ]





# import json
# import time
# import requests as _requests
# from destination_client import call_destination

# LLM_DESTINATION    = "SAP_GEN_AI_HUB"
# LLM_MODEL          = "gpt-4.1"
# LLM_API_PATH       = "/chat/completions?api-version=2024-10-21"
# LLM_RESOURCE_GROUP = "default"
# MAX_RETRIES        = 3
# RETRY_DELAY_MS     = 2000


# def _call_llm_with_retry(system_prompt: str, user_prompt: str, max_tokens: int = 2000) -> str:
#     last_error = None
#     for attempt in range(1, MAX_RETRIES + 1):
#         try:
#             print(f"[LLM] Attempt {attempt}/{MAX_RETRIES}")
#             resp = call_destination(
#                 destination_name=LLM_DESTINATION,
#                 path=LLM_API_PATH,
#                 method="POST",
#                 extra_headers={"ai-resource-group": LLM_RESOURCE_GROUP},
#                 json_body={
#                     "model":           LLM_MODEL,
#                     "messages": [
#                         {"role": "system", "content": system_prompt},
#                         {"role": "user",   "content": user_prompt},
#                     ],
#                     "temperature":     0.1,
#                     "max_tokens":      max_tokens,
#                     "top_p":           0.95,
#                     "response_format": {"type": "json_object"},
#                 },
#                 timeout=60,
#             )
#             if resp.status_code in (500, 502, 503, 504):
#                 raise _requests.HTTPError(f"Retryable HTTP {resp.status_code}", response=resp)
#             resp.raise_for_status()
#             data = resp.json()
#             print(f"[LLM] Success on attempt {attempt} — tokens: {data.get('usage', {}).get('total_tokens', '?')}")
#             return data["choices"][0]["message"]["content"]

#         except Exception as e:
#             last_error = e
#             msg    = str(e).lower()
#             status = getattr(getattr(e, "response", None), "status_code", None)
#             is_retryable = (
#                 status in (500, 502, 503, 504)
#                 or any(kw in msg for kw in ("eof", "econnreset", "etimedout", "econnrefused", "connection"))
#             )
#             print(f"[LLM] Attempt {attempt} failed — {type(e).__name__}: {e}")
#             if is_retryable and attempt < MAX_RETRIES:
#                 delay = RETRY_DELAY_MS * (2 ** (attempt - 1)) / 1000
#                 print(f"[LLM] Retryable — waiting {delay:.0f}s")
#                 time.sleep(delay)
#             else:
#                 break

#     raise RuntimeError(f"LLM call failed after {MAX_RETRIES} attempts: {last_error}")


# def _parse_llm_json(raw: str) -> list[dict]:
#     result = json.loads(raw)
#     if isinstance(result, list):
#         return result
#     if isinstance(result, dict):
#         for key in result:
#             if isinstance(result[key], list):
#                 return result[key]
#         if all(str(k).isdigit() for k in result.keys()):
#             return [result[k] for k in sorted(result.keys(), key=lambda x: int(x))]
#     return []


# def classify_and_match_batch(items: list[dict], gl_matrix: list[dict]) -> list[dict]:
#     if not items:
#         return []

#     matrix_text = json.dumps(gl_matrix, indent=2)
#     items_text  = ""
#     for i, item in enumerate(items):
#         items_text += f"""
# Item {i+1}:
#   ShortText:    {item.get('ShortText', '')}
#   LongText:     {item.get('LongText', '')}
#   Project_Type: {item.get('Project_Type', '')}
#   Ownership:    {item.get('Ownership_Type', '')}
#   TotalValue:   {item.get('TotalValue', 0)}
# """

#     system_prompt = f"""You are an SAP Financial Accounting expert.

# Determine the correct GL account for each PO item using the GL Matrix below.

# GL MATRIX (complete):
# {matrix_text}

# INSTRUCTIONS:

# STEP 1 — Keyword check on LongText (if LongText empty, use ShortText):
#   maintenance, support, warranty → zlt_keyword = "MAINTENANCE / SUPPOR"
#   professional service, ps, development cost, manpower cost, mandays,
#   configuration, migration, design, solutioning, upgrade, enhancements,
#   implementation, integration, customization, testing → zlt_keyword = "PROFESSIONAL SERVICE"
#   If neither → zlt_keyword = "" (blank)

# STEP 2 — Determine zapplication and zlicence_type:
#   If "MAINTENANCE / SUPPOR": zapplication = "", zlicence_type = ""
#   If "PROFESSIONAL SERVICE": zapplication = "", zlicence_type = PERPETUAL or TERM/SUBSC
#   If blank: zapplication = SOFTWARE | HARDWARE | SOFTWARE / HARDWARE | HARDWARE/ RENOVATION
#             zlicence_type = PERPETUAL or TERM/SUBSC (if SOFTWARE), "" (if HARDWARE)

# STEP 3 — Match GL Matrix on all fields. Closest row if no exact match.

# Return ONLY a JSON array with exactly {len(items)} objects:
# [
#   {{
#     "index": 1,
#     "zlt_keyword": "...",
#     "zapplication": "...",
#     "zlicence_type": "...",
#     "zgl_account": "62308",
#     "AIConfidence": "HIGH | MEDIUM | LOW",
#     "AIReasoning": "brief explanation"
#   }}
# ]"""

#     user_prompt = f"Determine GL accounts for these {len(items)} PO items:\n{items_text}"

#     raw = _call_llm_with_retry(system_prompt, user_prompt, max_tokens=2000)
#     print(f"[LLM] Raw response (first 300 chars): {raw[:300]}")

#     try:
#         results = _parse_llm_json(raw)
#     except json.JSONDecodeError as e:
#         print(f"[LLM] JSON parse error: {e}")
#         return [
#             {"index": i+1, "zlt_keyword": "", "zapplication": "",
#              "zlicence_type": "", "zgl_account": "",
#              "AIConfidence": "LOW", "AIReasoning": f"JSON parse failed: {str(e)}"}
#             for i in range(len(items))
#         ]

#     return [
#         {
#             "index":         r.get("index", i+1),
#             "zlt_keyword":   r.get("zlt_keyword", ""),
#             "zapplication":  r.get("zapplication", ""),
#             "zlicence_type": r.get("zlicence_type", ""),
#             "zgl_account":   str(r.get("zgl_account", "")),
#             "AIConfidence":  r.get("AIConfidence", "LOW"),
#             "AIReasoning":   r.get("AIReasoning", ""),
#         }
#         for i, r in enumerate(results)
#     ]