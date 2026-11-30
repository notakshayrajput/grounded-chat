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
| `QDRANT_URL` | HTTPS endpoint of the managed Qdrant cluster |
| `QDRANT_API_KEY` | Cluster API key; use a read-only key for the API when available |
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

## Publish the cloud index and API

Create a **Free** Qdrant Cloud cluster. Add `QDRANT_URL` and `QDRANT_API_KEY` to
the ignored local `.env`; a cluster key with write access is needed for publication.
Stop any local chatbot or Functions process holding the local database, then run:

```powershell
.\.venv\Scripts\python.exe publish_index.py
```

This copies existing vectors, document text and metadata without any paid embedding
calls. It builds a new remote collection, creates the `scope` payload index needed
by Cloud strict mode, verifies the point count, then atomically switches the
`knowledge_base` alias. Previous remote collections remain available for rollback.
Future document updates follow the same process: rebuild locally, then publish.
An API restart is unnecessary after a remote alias switch.

Both Qdrant settings must be present together. Azure startup refuses a local database
or an empty `API_ACCESS_KEY`. Remote errors return a generic HTTP 502 response.
The local CLI and index builder continue to use the local database.

Deploy after the cloud index is populated:

```powershell
./deploy/Deploy-Azure.ps1
```

The script runs the offline tests, creates an allowlisted ZIP, sets private app
settings without printing their values, requests a Linux remote build, and checks
`/health`. It generates a separate strong production Bearer key under ignored
`storage/azure/api_access_key.txt`; this is the value for the portfolio proxy's
encrypted `CHAT_API_ACCESS_KEY`. Settings JSON also contains secrets and must stay
outside Git. Source documents, local indexes, tests, local settings and `.env` are
excluded from the deployment ZIP. The curated `professional_profile.md` is a runtime
dependency and is intentionally included; unreviewed `INTERVIEW_QA_REVIEW.md` is excluded.
Do not publish the entire repository directory.

The HTTP API can use a read-only cluster key after publication. A publisher still
needs its own write-capable key for future updates.

## Provisioned resources and cost target

Deployment preparation on 30 November 2026 created these in Azure subscription 1:

| Resource | Configuration |
| --- | --- |
| `rg-ask-akshay` | Resource group in Central India |
| `staskakshay39274` | Standard LRS host/deployment storage, private blobs, TLS 1.2 |
| `ask-akshay-api-39274` | Python 3.12, Flex Consumption, 512 MB, HTTPS only |
| `ask-akshay-monthly` | INR 150 monthly resource-group budget; alerts at 80% and 100% |

The API was deployed and verified on 30 November 2026 at
`https://ask-akshay-api-39274.azurewebsites.net`. Health returned HTTP 200,
unauthenticated chat returned HTTP 401, and authenticated professional, personal
and unsupported-question checks all returned HTTP 200 with the expected behavior.
The free Qdrant cluster is in AWS Seoul. The approved knowledge refresh contains
17 published chunks, including 10 from the confirmed professional profile. Remote
payloads were verified against the rebuilt local index, and the previous collection
was retained for rollback.
The public portfolio connection is live on `https://www.akshayrajput.in/` and
`https://akshayrajput.in/`. Cloudflare Pages project `resumewebsite` has an
encrypted `CHAT_API_ACCESS_KEY` and the `CHAT_QUOTA` D1 binding. The D1 database
`ask-akshay-chat-quota` is located in APAC and uses the shared quota table.
Live checks covered both domains, professional answers, conversation follow-ups,
personal-profile retrieval, invalid origins, input validation, browser-visible
credentials, and the actual widget's answer display and New chat behavior.

The portfolio was initially published using Wrangler. Both repositories are now
synchronized to GitHub, and Cloudflare production serves the committed portfolio UI.
The proxy uses `redirect: "manual"` and rejects non-success responses, avoiding
the unsupported redirect mode in the selected Cloudflare compatibility runtime.

The app has no always-ready instances. Its maximum scale is 40 instances, the
configured low Flex limit; this does not reserve or continuously run 40 instances.
Application Insights was not enabled to avoid unbounded log ingestion charges.
The API has a per-process limit of 10 attempts per minute. The prepared Cloudflare
portfolio proxy additionally uses a shared D1 quota: five per visitor per minute,
100 attempts per UTC day and 1,000 per UTC month. Quota failure stops model calls.

The hosting target is below INR 200/month at this low volume, excluding separately
funded OpenAI usage. Free allowances depend on the subscription offer and usage.
Azure storage, transactions and outbound transfer remain metered, and budgets
send alerts rather than enforcing a spending ceiling. Do not enable paid Qdrant
tiers, always-ready Functions instances or additional paid services without
rechecking this target. Qdrant's free tier can suspend after one week of inactivity
and delete after four weeks; keep the local index for recovery and reactivate the
cluster if needed. It has no uptime SLA.

The portfolio is hosted on Cloudflare Pages. Its server function needs the Azure
URL, the encrypted proxy secret, and a `CHAT_QUOTA` D1 binding. The static preview
server on port 4173 displays the widget but cannot execute Pages Functions.

`.funcignore` excludes local documents, the local database, environment files,
virtual environment and tests. It includes `guardrails.md` and all runtime Python
modules. If you configure another document folder inside the repository, add it to
both `.gitignore` and `.funcignore` before publishing.

The preparation script only writes local files; `Deploy-Azure.ps1` updates the
existing Azure app. Local health checks do not call OpenAI; chat and embedding
calls still use paid APIs.

References: [Python Functions guide](https://learn.microsoft.com/en-us/azure/azure-functions/functions-reference-python),
[local settings](https://learn.microsoft.com/en-us/azure/azure-functions/functions-develop-local),
[Flex settings](https://learn.microsoft.com/en-us/azure/azure-functions/functions-app-settings#flex-consumption-plan-deprecations),
and [HTTP routing](https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-http-webhook-trigger).
Also see [Functions pricing](https://azure.microsoft.com/en-in/pricing/details/functions/),
[budget behavior](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/tutorial-acm-create-budgets),
and [Qdrant free-cluster limitations](https://qdrant.tech/documentation/cloud/create-cluster/).
