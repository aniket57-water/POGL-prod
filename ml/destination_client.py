import os
import json
import time
import requests
from urllib.parse import urlencode


# ---------------------------------------------------------------------------
# Load local VCAP_SERVICES from default-env.json
# ---------------------------------------------------------------------------

def load_local_vcap():
    """
    When running locally, load VCAP_SERVICES from default-env.json.

    In Cloud Foundry, VCAP_SERVICES is provided automatically.
    """

    if os.environ.get("VCAP_SERVICES"):
        return

    path = os.path.join(
        os.path.dirname(__file__),
        "default-env.json"
    )

    if not os.path.exists(path):
        return

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        if "VCAP_SERVICES" in data:
            os.environ["VCAP_SERVICES"] = json.dumps(
                data["VCAP_SERVICES"]
            )

            print(
                "[DestClient] Loaded VCAP_SERVICES "
                "from default-env.json"
            )

    except Exception as e:
        raise RuntimeError(
            f"Could not load default-env.json: {e}"
        )


load_local_vcap()


# ---------------------------------------------------------------------------
# Token cache
# ---------------------------------------------------------------------------

_TOKENS: dict[str, tuple[str, float]] = {}


# ---------------------------------------------------------------------------
# Read service credentials from VCAP_SERVICES
# ---------------------------------------------------------------------------

def _vcap_service(label: str) -> dict | None:
    services = json.loads(os.getenv("VCAP_SERVICES", "{}"))

    for entry in services.get(label, []):
        if entry.get("credentials"):
            return entry   # return full entry, not only credentials

    return None


# ---------------------------------------------------------------------------
# OAuth client-credentials token helper
# ---------------------------------------------------------------------------

def _client_token(
    creds: dict,
    token_url: str,
    cache_key: str,
) -> str:
    """
    Obtain an OAuth2 client-credentials token.

    creds:
        Service credentials containing clientid/clientsecret.

    token_url:
        XSUAA URL where the token is requested.
    """

    token, expires = _TOKENS.get(
        cache_key,
        ("", 0.0),
    )

    if token and time.time() < expires - 60:
        return token

    # some bindings give the token url with /oauth/token already on it
    # (connectivity token_service_url) - don't add it twice
    base = token_url.rstrip('/')
    if not base.endswith('/oauth/token'):
        base = f"{base}/oauth/token"

    response = requests.post(
        base,
        data={
            "grant_type": "client_credentials",
        },
        auth=(
            creds["clientid"],
            creds["clientsecret"],
        ),
        timeout=30,
    )

    response.raise_for_status()

    body = response.json()

    access_token = body["access_token"]
    expires_in = int(
        body.get("expires_in", 3600)
    )

    _TOKENS[cache_key] = (
        access_token,
        time.time() + expires_in,
    )

    return access_token


# ---------------------------------------------------------------------------
# Get destination from BTP Destination Service
# ---------------------------------------------------------------------------

def get_destination(name: str) -> dict:
    """
    Resolve a destination from the BTP Destination Service.

    Works with:
      - local development using default-env.json -> VCAP_SERVICES
      - Cloud Foundry using injected VCAP_SERVICES

    Destination Service provides:
      - actual S/4 URL
      - authentication
      - ProxyType
      - Cloud Connector Location ID
      - SAP client

    XSUAA provides the OAuth token endpoint used to
    authenticate against the Destination Service.
    """

    # -----------------------------------------------------------------------
    # Get Destination Service credentials
    # -----------------------------------------------------------------------

    destination_entry = _vcap_service("destination")

    if not destination_entry:
        raise RuntimeError(
            "Destination Service binding not found in VCAP_SERVICES."
        )

    destination_creds = destination_entry["credentials"]

    print(
        "[DestClient] Using Destination Service instance:",
        destination_entry.get("name"),
        flush=True,
    )

    if not destination_creds:
        raise RuntimeError(
            "Destination Service binding not found in VCAP_SERVICES."
        )

    # -----------------------------------------------------------------------
    # Get XSUAA credentials
    # -----------------------------------------------------------------------

    xsuaa_entry = _vcap_service("xsuaa")
    xsuaa_creds = xsuaa_entry["credentials"] if xsuaa_entry else {}

    # -----------------------------------------------------------------------
    # Obtain token for Destination Service
    #
    # IMPORTANT:
    #   clientid/clientsecret -> Destination Service credentials
    #   token endpoint        -> XSUAA url
    # -----------------------------------------------------------------------

    # destination service binding has its own token url - use that,
    # the app xsuaa url only as a fallback
    token_base = destination_creds.get("url") or xsuaa_creds.get("url")
    if not token_base:
        raise RuntimeError(
            "No token url in the destination binding (or xsuaa) - "
            "check the service bindings of fi-pogl-ml."
        )

    print(
        "[DestClient] Destination token URL:",
        token_base,
        flush=True,
    )
    print(
        "[DestClient] Destination clientid:",
        destination_creds.get("clientid", "")[:12] + "...",
        flush=True,
    )

    destination_token = _client_token(
        destination_creds,
        token_base,
        "destination",
    )

    # -----------------------------------------------------------------------
    # Destination Service lookup URL
    # -----------------------------------------------------------------------

    lookup_url = (
        f"{destination_creds['uri']}"
        f"/destination-configuration/v1/destinations/{name}"
    )

    print(
        f"[DestClient] Looking up destination "
        f"'{name}' from BTP...",
        flush=True,
    )

    # -----------------------------------------------------------------------
    # Call Destination Service
    # -----------------------------------------------------------------------

    response = requests.get(
        lookup_url,
        headers={
            "Authorization": f"Bearer {destination_token}",
            "Accept": "application/json",
        },
        timeout=30,
    )

    if response.status_code == 404:
        raise RuntimeError(
            f"Destination '{name}' does not exist "
            "in the BTP subaccount."
        )

    response.raise_for_status()

    payload = response.json()

    config = payload.get(
        "destinationConfiguration",
        {},
    )

    if not config:
        raise RuntimeError(
            f"Destination Service returned no configuration "
            f"for destination '{name}'."
        )

    # -----------------------------------------------------------------------
    # Authentication for S/4
    # -----------------------------------------------------------------------

    headers = {}

    # OAuth-style authTokens returned by Destination Service
    for token_entry in (
        payload.get("authTokens", [])
        or []
    ):
        if token_entry.get("value"):
            headers["Authorization"] = (
                f"{token_entry.get('type', 'Bearer')} "
                f"{token_entry['value']}"
            )

    # BasicAuthentication
    if (
        "Authorization" not in headers
        and config.get("User")
    ):
        headers["Authorization"] = (
            requests.auth._basic_auth_str(
                config["User"],
                config.get("Password", ""),
            )
        )

    # -----------------------------------------------------------------------
    # Return resolved destination
    # -----------------------------------------------------------------------

    return {
        "name": name,

        "url": config.get(
            "URL",
            "",
        ).rstrip("/"),

        "headers": headers,

        "proxy_type": config.get(
            "ProxyType",
            "Internet",
        ),

        "location_id": config.get(
            "CloudConnectorLocationId",
            "",
        ),

        "sap_client": config.get(
            "sap-client",
        ),
    }


# ---------------------------------------------------------------------------
# Call destination
# ---------------------------------------------------------------------------

def call_destination(
    destination_name: str,
    path: str,
    method: str = "GET",
    extra_headers: dict | None = None,
    params: dict | None = None,
    json_body: dict | None = None,
    verify_ssl: bool = True,
    timeout: int = 60,
) -> requests.Response:
    """
    Call an endpoint through a BTP destination.

    For an OnPremise destination:

        Python
          ↓
        Connectivity Service Proxy
          ↓
        Cloud Connector
          ↓
        S/4HANA
    """

    # -----------------------------------------------------------------------
    # Resolve BTP destination
    # -----------------------------------------------------------------------

    dest = get_destination(
        destination_name
    )

    # -----------------------------------------------------------------------
    # Headers
    # -----------------------------------------------------------------------

    headers = {
        **dest["headers"],
        "Accept": "application/json",
    }

    if json_body is not None:
        headers["Content-Type"] = (
            "application/json"
        )

    if extra_headers:
        headers.update(
            extra_headers
        )

    # -----------------------------------------------------------------------
    # Query parameters
    # -----------------------------------------------------------------------

    query = dict(
        params or {}
    )

    # Add SAP client from destination
    if (
        dest.get("sap_client")
        and "sap-client" not in query
    ):
        query["sap-client"] = (
            dest["sap_client"]
        )

    # -----------------------------------------------------------------------
    # Build URL
    # -----------------------------------------------------------------------

    url = (
        dest["url"]
        + path
    )

    if query:
        query_string = urlencode(
            query,
            safe="$,@:/() '"
        )

        url = (
            f"{url}?{query_string}"
        )

    # -----------------------------------------------------------------------
    # Connectivity proxy
    # -----------------------------------------------------------------------

    proxies = None

    if dest.get("proxy_type") == "OnPremise":

        connectivity_entry = _vcap_service("connectivity")

        if not connectivity_entry:
            raise RuntimeError(
                "Destination is OnPremise but Connectivity Service binding was not found."
            )

        connectivity_creds = connectivity_entry["credentials"]

        print(
            "[DestClient] Using Connectivity Service instance:",
            connectivity_entry.get("name"),
            flush=True,
        )

        if not connectivity_creds:
            raise RuntimeError(
                "Destination is OnPremise but "
                "Connectivity Service binding "
                "was not found."
            )

        # Current credential name
        proxy_host = connectivity_creds.get(
            "onpremise_proxy_host"
        )

        # Current credential name, with older fallback
        proxy_port = (
            connectivity_creds.get(
                "onpremise_proxy_http_port"
            )
            or connectivity_creds.get(
                "onpremise_proxy_port"
            )
        )

        if not proxy_host or not proxy_port:
            raise RuntimeError(
                "Connectivity proxy host/port "
                "not found in VCAP_SERVICES."
            )

        proxy_url = (
            f"http://{proxy_host}:{proxy_port}"
        )

        proxies = {
            "http": proxy_url,
            "https": proxy_url,
        }

        # Get Connectivity Service token
        connectivity_token_url = (
            connectivity_creds.get("token_service_url")
            or connectivity_creds.get("url")
        )

        if not connectivity_token_url:
            raise RuntimeError(
                "Connectivity Service binding does not contain "
                "'token_service_url' or 'url'."
            )

        connectivity_token = _client_token(
            connectivity_creds,
            connectivity_token_url,
            "connectivity",
        )

        headers["Proxy-Authorization"] = (
            f"Bearer {connectivity_token}"
        )

        # Cloud Connector Location ID
        if dest.get("location_id"):
            headers[
                "SAP-Connectivity-SCC-Location_ID"
            ] = dest["location_id"]

        print(
            "[DestClient] OnPremise — "
            f"routing via connectivity proxy: "
            f"{proxy_url}"
        )

    else:

        print(
            "[DestClient] Destination uses "
            "Internet proxy/direct routing"
        )

    # -----------------------------------------------------------------------
    # Execute HTTP request
    # -----------------------------------------------------------------------

    print(
        f"[DestClient] Calling "
        f"{method} {url}"
    )

    response = requests.request(
        method=method.upper(),
        url=url,
        headers=headers,
        json=json_body,
        proxies=proxies,
        verify=verify_ssl,
        timeout=timeout,
    )

    return response