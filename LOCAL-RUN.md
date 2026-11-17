# Run locally on Windows

The app contains a CAP OData service, a SAPUI5 dashboard, and a Python AI API.

## Install

From the project root:

```powershell
npm ci
python -m venv ml/.venv-local
ml/.venv-local/Scripts/python.exe -m pip install -r ml/requirements.txt
```

If CAP reports a missing `better_sqlite3.node` binary (observed with npm 11's
install-script policy), install its prebuilt binary from the project root:

```powershell
Push-Location node_modules/better-sqlite3
node ../prebuild-install/bin.js
Pop-Location
```

The bundled `ml/.venv` is not a usable Windows environment. Use the separate
environment above. The bundled approuter dependencies declare Node 20/22 support;
the local CAP startup was attempted using the installed Node 24.

## Start

In one terminal, from the project root:

```powershell
npm start
```

Open `http://localhost:4004/com.ncs.fi.pogl/index.html`.
The OData service is at `http://localhost:4004/odata/v4/pogl/`.

The Purchase Orders filter loads company codes from
`/odata/v4/pogl/CompanyCodes`, backed by S/4 service
`ZFI_CDSC_PROJ_MAR_CCFY_CDS`. Every backend PO read first fetches the company
codes, then sends one S/4 request with their CompanyCode conditions joined by
OR, preserving the dashboard's date filter, sort, and paging.
The dashboard and its Company Code input are unchanged; that input filters the
displayed rows. AI refresh also retrieves every code from that service, passes
them together to the Python API, and posts the resulting items to S/4. CAP checks each returned
row's company code before posting. No company code is hardcoded or selected
for refresh.

In a second terminal:

```powershell
cd ml
.venv-local/Scripts/python.exe -X utf8 -m uvicorn main:app --host 127.0.0.1 --port 8000
```

UTF-8 mode is needed for the Python application's Unicode log messages on
Windows. Health endpoint: `http://127.0.0.1:8000/health`.

## Backend configuration

CAP uses the existing local `.env`, `default-env.json`, and private CDS settings.
The Python API uses `ml/.env` and `ml/default-env.json`. Keep credentials private.
Both need working BTP destination credentials and access to the configured S/4
destination. Prediction also needs the configured AI Hub credentials.

The BAS-specific `destinations` override has been removed from the root `.env`.
It routed requests through Business Application Studio's built-in proxy at
`127.0.0.1:8887`, which is unavailable on this Windows machine. CAP now uses the
BTP destination service. Its current credentials return HTTP 401 `invalid_client`
(`Bad credentials`), so they must be refreshed before PO reads will work.
Python's separate destination credentials also returned HTTP 401 during GL
matrix loading.

The private hybrid bindings refer to CF API `https://api.cf.ap11.hana.ondemand.com`,
org `Singapore Telecommunications Ltd_ncs-non-prod`, space `NCS_DEV`.
After signing into that target and checking the binding service instances and
keys in `.cdsrc-private.json`, `npm run watch:hybrid` resolves those bindings.
This script now works in Windows shells. The currently active CF target is a
different region/org, so its login does not establish access to these services.

Python may start with `gl_matrix_loaded: false` when destination authentication
fails. A successful health response alone does not establish S/4 or AI access.

The dashboard refresh action calls Python and writes results to S/4HANA. Only
use it when the target system and credentials have been verified.

Stop each service with Ctrl+C in its terminal.

The local check confirmed HTTP 200 for the CAP landing page, UI index and
manifest, and OData metadata. It did not establish working PO reads or AI
prediction. npm reported 25 dependency vulnerabilities during installation.
