# Azure Functions setup

The existing FastAPI app is wrapped by `function_app.py`. Routes remain
`GET /health`, `POST /chat` and `GET /docs`, without an `/api` prefix.
CLI chat and Uvicorn still work as before.

## Run locally

Use Python 3.12 and Azure Functions Core Tools v4. From this repository in
PowerShell, install the dependencies, activate the environment and create the
local runtime settings if they do not exist. Start Azurite in a separate terminal
first (requires Node.js/npm; the first run downloads the emulator):

```powershell
npx --yes azurite --silent --location storage/azurite
```

Keep that terminal running. In the API terminal:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\Activate.ps1
if (-not (Test-Path local.settings.json)) { Copy-Item local.settings.example.json local.settings.json }
func start
```

Keep your existing `.env` with `OPENAI_API_KEY` and API settings. Build the vector
index with `python create_index.py` first if needed. Close Uvicorn, CLI chat and
search before starting Functions: only one process can own the local Qdrant index.

Open [health](http://localhost:7071/health) or [API docs](http://localhost:7071/docs).
For Bruno, use `http://localhost:7071/chat` with the same JSON body and optional
Bearer key as the existing API. Conversation history remains client-managed.

`local.settings.json` is ignored by Git and publishing. Its
`AzureWebJobsStorage=UseDevelopmentStorage=true` points to local Azurite; it
does not connect to a paid Azure storage account. Emulator files stay under the
ignored `storage/azurite/` folder. Stop both terminals with Ctrl+C when done.
Azure hosting requires a real host storage account configured during provisioning.

## Settings for Azure hosting

Configure these in the Function App's environment variables instead of uploading
`.env` or `local.settings.json`:

| Setting | Value / purpose |
| --- | --- |
| `OPENAI_API_KEY` | Your secret OpenAI API key |
| `API_ACCESS_KEY` | A strong secret Bearer key for your portfolio backend |
| `API_REQUESTS_PER_MINUTE` | `20` initially; this limit is per process |
| `CORS_ORIGINS` | Actual browser origins, if browsers call this API directly |
| `AzureWebJobsStorage` | Host storage connection configured when provisioning Azure |

Choose a Linux Function App with Python 3.12 and the Functions v4 runtime.
The intended plan is Flex Consumption with no always-ready instances.
Provision runtime and scaling settings through Azure's CLI/portal. Flex Consumption
uses its runtime configuration rather than the local `FUNCTIONS_WORKER_RUNTIME`
setting, and does not support `FUNCTIONS_WORKER_PROCESS_COUNT`. Keep those two
settings local; do not copy them into Flex app settings.

The Functions HTTP trigger uses anonymous authorization so the API's existing
`Authorization: Bearer ...` protection works without a second Azure function key.
Set a nonempty `API_ACCESS_KEY` in Azure. Keep it in your portfolio's backend proxy,
never browser JavaScript. Health and API docs remain public. The process rate limit
is not a shared limit across Azure instances.

## Remaining step before deployment

**The app still uses a local Qdrant index. Do not publish it yet.**
The next step is to connect the API to a hosted Qdrant service or implement a durable
Azure storage strategy. A remote service allows multiple Functions instances to
share the same indexed documents. Its connection settings will be added with that
change; the current app does not read remote Qdrant settings yet.

`.funcignore` excludes local documents, the local database, environment files,
virtual environment and tests. It includes `guardrails.md` and all runtime Python
modules. If you configure another document folder inside the repository, add it to
both `.gitignore` and `.funcignore` before publishing.

No Azure resources are created by these files. Local health checks do not call
OpenAI; chat and embedding calls still use paid APIs.

References: [Python Functions guide](https://learn.microsoft.com/en-us/azure/azure-functions/functions-reference-python),
[local settings](https://learn.microsoft.com/en-us/azure/azure-functions/functions-develop-local),
[Flex settings](https://learn.microsoft.com/en-us/azure/azure-functions/functions-app-settings#flex-consumption-plan-deprecations),
and [HTTP routing](https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-http-webhook-trigger).
