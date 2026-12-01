import os
import random
import asyncio
import requests

from destination_client import call_destination

AI_HUB_DESTINATION = os.getenv("AI_HUB_DESTINATION", "aicore")
AI_HUB_API_VERSION = os.getenv("AI_HUB_API_VERSION", "2024-10-21")
AI_HUB_RESOURCE_GROUP = os.getenv("AI_HUB_RESOURCE_GROUP", "RG-NCS-PRD")
MODEL_NAME = os.getenv("LLM_MODEL_DEPLOYMENT_NAME", "gpt-4-llm-prd")
AI_DEPLOYMENT_ID = os.getenv("AI_DEPLOYMENT_ID")
AI_HUB_PATH = (f"/v2/inference/deployments/{AI_DEPLOYMENT_ID}" if AI_DEPLOYMENT_ID else "") + "/chat/completions"

MAX_RETRIES = 3
RETRY_DELAY_S = 2.0
SERVER_ERROR_DELAY_S = 5.0
RETRYABLE_STATUS = {429, 500, 502, 503, 504}

async def ping_llm() -> str:
    """Minimal end-to-end check: destination lookup, token, resource group, deployment."""
    return await call_sap_llm(
        system_prompt="You are a helpful assistant that responds in valid JSON.",
        user_prompt='Reply with exactly this JSON: {"status": "ok"}',
        max_tokens=20,
    )

async def call_sap_llm(system_prompt: str, user_prompt: str, max_tokens: int = 2000) -> str:
    print(f"[AI] Prompt sizes — system: {len(system_prompt)} | user: {len(user_prompt)} | total: {len(system_prompt) + len(user_prompt)}")

    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "top_p": 0.95,
        "response_format": {"type": "json_object"},
    }

    last_exception = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            print(f"[AI] Attempt {attempt}/{MAX_RETRIES}")

            response = await asyncio.to_thread(
                call_destination,
                destination_name=AI_HUB_DESTINATION,
                path=AI_HUB_PATH,
                method="POST",
                params={"api-version": AI_HUB_API_VERSION},
                json_body=payload,
                extra_headers={"AI-Resource-Group": AI_HUB_RESOURCE_GROUP},
                timeout=60,
            )
            response.raise_for_status()

            data = response.json()
            choice = (data.get("choices") or [{}])[0]
            finish_reason = choice.get("finish_reason")
            total_tokens = data.get("usage", {}).get("total_tokens", "N/A")
            print(f"[AI] Success on attempt {attempt} — tokens: {total_tokens} | finish_reason: {finish_reason}")

            if finish_reason == "length":
                # JSON mode + truncation = invalid JSON downstream; raise max_tokens or shrink the batch
                print("[AI] WARNING: response truncated (finish_reason=length)")
            elif finish_reason and finish_reason != "stop":
                print(f"[AI] Unexpected finish_reason: {finish_reason}")

            return choice.get("message", {}).get("content") or ""

        except requests.RequestException as error:
            last_exception = error
            status = None
            resp = getattr(error, "response", None)

            if resp is not None:
                status = resp.status_code
                print(f"[AI] Error body: {resp.text[:300]}")

            # network errors / timeouts have no response -> retryable
            is_retryable = status is None or status in RETRYABLE_STATUS
            print(f"[AI] Attempt {attempt} failed — status: {status or 'N/A'} | msg: {error}")

            if is_retryable and attempt < MAX_RETRIES:
                retry_after = 0
                if resp is not None:
                    try:
                        retry_after = int(resp.headers.get("retry-after", "0"))
                    except ValueError:
                        retry_after = 0

                is_5xx = status in {500, 502, 503, 504}
                backoff = SERVER_ERROR_DELAY_S if is_5xx else RETRY_DELAY_S * (2 ** (attempt - 1))
                delay = (retry_after if status == 429 and retry_after else backoff) + random.uniform(0, 0.5)

                print(f"[AI] Waiting {delay:.1f}s before attempt {attempt + 1}")
                await asyncio.sleep(delay)
            else:
                if not is_retryable:
                    print(f"[AI] Non-retryable error ({status}) — aborting")
                break

    raise RuntimeError(f"AI Hub call failed after {MAX_RETRIES} attempts: {last_exception}")

# import os
# import time
# import asyncio
# import httpx
# from typing import Dict, Any, Optional

# # ── Global Token Cache ────────────────────────────────────────────────────────
# _token_cache: Dict[str, Any] = {"token": None, "expires_at": 0}
# _cache_lock = asyncio.Lock()

# async def get_ai_hub_token() -> str:
#     """
#     Fetches and caches the OAuth2 token from SAP BTP.
#     Thread/Task safe using an asyncio Lock.
#     """
#     global _token_cache
#     now = time.time() * 1000  # Milliseconds to match JavaScript Date.now()

#     async with _cache_lock:
#         # Re-use cached token if valid (with 60-second safety buffer)
#         if _token_cache["token"] and now < (_token_cache["expires_at"] - 60000):
#             print("[AI] Using cached token")
#             return _token_cache["token"]

#         token_url = os.getenv("AI_HUB_TOKEN_URL")
#         client_id = os.getenv("AI_HUB_CLIENT_ID")
#         client_secret = os.getenv("AI_HUB_CLIENT_SECRET")

#         if not token_url or not client_id or not client_secret:
#             raise ValueError("[AI] Missing required AI_HUB credentials in environment variables.")

#         print(f"[AI] Fetching new token from: {token_url}")
        
#         async with httpx.AsyncClient() as client:
#             response = await client.post(
#                 token_url,
#                 headers={"Content-Type": "application/x-www-form-urlencoded"},
#                 data={
#                     "grant_type": "client_credentials",
#                     "client_id": client_id,
#                     "client_secret": client_secret,
#                 },
#                 timeout=10.0
#             )
            
#             if response.status_code != 200:
#                 raise RuntimeError(f"AI Hub token fetch failed: {response.status_code} - {response.text}")
            
#             data = response.json()
#             expires_in = data.get("expires_in", 3600)
#             print(f"[AI] Token fetched — expires_in: {expires_in}s")
            
#             _token_cache = {
#                 "token": data["access_token"],
#                 "expires_at": now + (expires_in * 1000)
#             }
#             return _token_cache["token"]


# # ── Call SAP AI Hub with retry + exponential backoff ─────────────────────────

# MAX_RETRIES = 3
# RETRY_DELAY_MS = 2000

# async def call_sap_llm(system_prompt: str, user_prompt: str, max_tokens: int = 2000) -> str:
#     """
#     Calls SAP AI Hub directly via REST with network validation and exponential backoff.
#     """
#     # Emulating destination configuration via URL endpoints
#     base_url = os.getenv("AI_HUB_BASE_URL","https://api.ai.prod-ap11.ap-southeast-1.aws.ml.hana.ondemand.com/v2/inference/deployments/d0669a89f5cf5b0c")  # e.g., the URL from your destination/service binding
#     resource_group = os.getenv("AI_HUB_RESOURCE_GROUP", "default")
#     model_name = os.getenv("LLM_MODEL_NAME", "gpt-4.1")
    
#     # Target path matching your working JS deployment endpoint configuration
#     path = f"{base_url}/chat/completions?api-version=2024-10-21"

#     print(f"[AI] Prompt sizes — system: {len(system_prompt)} chars | user: {len(user_prompt)} chars")

#     last_exception = None

#     for attempt in range(1, MAX_RETRIES + 1):
#         try:
#             print(f"[AI] Attempt {attempt}/{MAX_RETRIES}")
#             token = await get_ai_hub_token()

#             headers = {
#                 "Authorization": f"Bearer {token}",
#                 "AI-Resource-Group": resource_group,
#                 "Content-Type": "application/json"
#             }

#             payload = {
#                 "model": model_name,
#                 "messages": [
#                     {"role": "system", "content": system_prompt},
#                     {"role": "user", "content": user_prompt}
#                 ],
#                 # 800 was cutting the json off for a batch of 10 (reasoning per item),
#                 # then json.loads failed and the whole batch fell back to LOW
#                 "max_tokens": max_tokens,
#                 "temperature": 0.0,  # Dropped variance for strict keyword parsing
#                 "top_p": 0.95,
#                 "response_format": {"type": "json_object"}
#             }

#             async with httpx.AsyncClient() as client:
#                 response = await client.post(path, json=payload, headers=headers, timeout=30.0)
                
#                 # Check for explicit HTTP status exceptions
#                 if response.status_code != 200:
#                     # Throw error to be caught by the retry logic code block below
#                     response.raise_for_status()

#                 data = response.json()
#                 usage = data.get("usage", {})
#                 print(f"[AI] Success on attempt {attempt} — tokens used: {usage.get('total_tokens', 'N/A')}")
                
#                 return data["choices"][0]["message"]["content"]

#         except (httpx.HTTPStatusError, httpx.RequestError) as error:
#             last_exception = error
#             status_code = None
#             err_msg = str(error)
            
#             if isinstance(error, httpx.HTTPStatusError):
#                 status_code = error.response.status_code
#                 print(f"[AI] Error body: {error.response.text[:300]}")

#             # Identify structural network errors or transient SAP server failures (500, 502, 503, 504)
#             err_msg_lower = err_msg.lower()
#             is_network = isinstance(error, httpx.RequestError)
#             is_retryable = is_network or (status_code in [429, 500, 502, 503, 504])
            
#             print(f"[AI] Attempt {attempt} failed — status: {status_code or 'N/A'} | msg: {err_msg}")

#             if is_retryable and attempt < MAX_RETRIES:
#                 # Exponential backoff calculation: 2000ms -> 4000ms -> 8000ms
#                 delay = (RETRY_DELAY_MS * (2 ** (attempt - 1))) / 1000.0
#                 print(f"[AI] Retryable error — waiting {delay}s before attempt {attempt + 1}")
#                 await asyncio.sleep(delay)
#             else:
#                 if not is_retryable:
#                     print(f"[AI] Non-retryable error ({status_code}) — aborting execution loop.")
#                 break

#     raise RuntimeError(f"AI Hub call failed after {MAX_RETRIES} attempts. Last Error: {last_exception}")