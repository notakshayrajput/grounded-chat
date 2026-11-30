# Grounded Chat

A small Python CLI and HTTP API chatbot that answers questions using your PDF, Markdown and text
files. It uses OpenAI for embeddings and answers, and Qdrant for local vector storage.

## Setup

These instructions use Windows PowerShell and Python 3.12. Open a terminal in the
repository folder.

### 1. Create the Python environment and install packages

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Activation is optional: the commands in this README call the environment's Python directly.
If you prefer to activate it, run:

```powershell
.\.venv\Scripts\Activate.ps1
```

You can then use `python` instead of `.\.venv\Scripts\python.exe`.

### 2. Configure your API key and document folder

Create `.env` from the example if you do not already have one:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` and enter your OpenAI API key:

```dotenv
OPENAI_API_KEY=your-openai-api-key
KNOWLEDGE_BASE_PATH=knowledge-base
```

The API key needs access to the configured models and available API credit/billing.
The default chat model is `gpt-6-luna`; the embedding model is `text-embedding-3-small`.

`KNOWLEDGE_BASE_PATH` accepts a relative path, resolved from the repository, or an
absolute path. For example:

```dotenv
KNOWLEDGE_BASE_PATH="C:/Users/your-name/Documents/My Knowledge"
```

### 3. Add your documents

For the default folder:

```powershell
New-Item -ItemType Directory -Path knowledge-base -Force | Out-Null
```

Put `.pdf`, `.md` or `.txt` files directly inside the configured folder. Subfolders
are not scanned. Save Markdown/text files as UTF-8. Scanned PDFs need OCR first;
encrypted PDFs are skipped.

Name optional personal profiles `*.personal.md` (for example,
`about_akshay.personal.md`). The loader marks these chunks as personal, and retrieval
excludes them by default. Questions naming hobbies, books, travel, relocation, or
other supported personal topics can retrieve them; short follow-ups such as
"Which ones?" can continue the immediately preceding personal topic. General
introductions and recruiter questions stay professional, including after a hobby
discussion. This is conservative keyword routing, not authentication or a private
vault: only put information here that visitors may ask about. If an unusual wording
misses a personal topic, name the topic explicitly.

After adding, replacing, or renaming documents, rebuild the index and restart the
CLI/API. Keep outdated resumes outside the scanned folder to avoid conflicting facts.

`.env`, `knowledge-base/` and `storage/` are ignored by Git. If you choose another
document folder inside the repository, add that folder to `.gitignore` too.

### 4. Build the index and start chatting

```powershell
.\.venv\Scripts\python.exe create_index.py
.\.venv\Scripts\python.exe chat.py
```

Type your question when prompted. Type `exit` or `quit`, or press Ctrl+C, to stop.
The chatbot retrieves passages from the saved index and is instructed to answer
using those passages, cite their numbered sources, and decline unsupported questions.
These prompt instructions reduce unsupported answers but do not guarantee accuracy.

## Important commands

Run these from the repository folder:

```powershell
# Print extracted document text and PDF page numbers.
.\.venv\Scripts\python.exe read_pdf.py

# Preview the first three chunks (1,000 characters, with 200-character overlap).
.\.venv\Scripts\python.exe chunk_text.py

# Create the index, or reuse an existing populated index without embedding again.
.\.venv\Scripts\python.exe create_index.py

# Rebuild after adding, editing, removing documents or changing KNOWLEDGE_BASE_PATH.
.\.venv\Scripts\python.exe create_index.py --rebuild

# Search for the three closest chunks without generating a chat answer.
.\.venv\Scripts\python.exe search.py

# Ask questions using the indexed documents.
.\.venv\Scripts\python.exe chat.py
```

After rebuilding, restart the chatbot or API so it opens the new index. A rebuild saves a
replacement before switching to it; the previous index remains locally as a backup.
Old and incomplete index folders are not automatically cleaned up.

Reading and chunking run locally without API calls. Creating/rebuilding the index
uses paid embedding calls. Search embeds each question; chat also calls the answer
model. Document text is sent to OpenAI for those operations, while the vector database
is saved locally in `storage/`.

## Web API

For embedding the widget in a portfolio, see the [client integration handoff](CLIENT_INTEGRATION_HANDOFF.md).

Start the local API with one worker:

```powershell
.\.venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000 --workers 1
```

Open [interactive API docs](http://127.0.0.1:8000/docs).
`GET /health` checks that the app started; `POST /chat` answers a question.
The index and guardrails must already exist before API startup.

From a second PowerShell terminal:

```powershell
$headers = @{}
# If API_ACCESS_KEY is configured, uncomment and enter that server access key:
# $headers.Authorization = "Bearer your-api-access-key"

$question = "Which programming languages are listed?"
$body = @{ message = $question; history = @() } | ConvertTo-Json -Depth 5
$reply = Invoke-RestMethod -Uri http://127.0.0.1:8000/chat -Method Post -Headers $headers -ContentType "application/json" -Body $body
$reply
```

A response contains `answer` and `sources`. Each retrieved source has an `id`,
`source` filename and optional PDF `page`; citation `[1]` refers to source ID 1.
Source metadata describes retrieved passages, not necessarily every passage used.

### Conversation context

This API is **stateless**. The frontend keeps its conversation and sends recent
messages with each new question. The response does not echo the full history.
Append the user question and `answer` to frontend history after each successful reply.
For example, a follow-up to the PowerShell request above:

```powershell
$history = @(
    @{ role = "user"; content = $question },
    @{ role = "assistant"; content = $reply.answer }
)
$body = @{ message = "Is React included among his technologies?"; history = $history } | ConvertTo-Json -Depth 5
Invoke-RestMethod -Uri http://127.0.0.1:8000/chat -Method Post -Headers $headers -ContentType "application/json" -Body $body
```

- Send only `role` and `content` in history. Store source metadata separately for display.
- History accepts only `user` and `assistant` roles, up to 10 messages, 4,000 characters
  per message and 12,000 characters total. Drop oldest messages when necessary.
- The new `message` is limited to 2,000 characters. Invalid requests return HTTP 422.
- The server retrieves fresh document passages for every question. Do not send document
  context, system prompts or guardrails from the frontend; extra fields are rejected.
- Client history is untrusted. It helps interpret follow-ups and cannot establish facts
  that are absent from the current retrieved passages.

This keeps conversation handling simple and suitable for multiple API instances or
future serverless hosting. If persistent chats across devices are needed later, store
history in a shared database behind authenticated session IDs. Server sessions change
where history is stored; they do not automatically remove the need to send relevant
history to the model.

### API settings and deployment

These optional settings are in `.env.example` and your local `.env`:

```dotenv
API_ACCESS_KEY=
API_REQUESTS_PER_MINUTE=20
CORS_ORIGINS=http://localhost:3000,http://localhost:5173
```

`API_ACCESS_KEY` protects `/chat` with `Authorization: Bearer <key>` when nonempty.
A blank value allows unauthenticated local development. Keep this key and
`OPENAI_API_KEY` on the server. For a public portfolio, have your portfolio backend
proxy requests to the protected API; never embed a server key in browser code.

`CORS_ORIGINS` is a comma-separated list of allowed browser origins. CORS controls
browser access; it is not authentication. Set your actual frontend origin as needed.

`API_REQUESTS_PER_MINUTE` limits chat attempts across the whole API process, not per
visitor. Excess requests return HTTP 429 with `Retry-After`. The counter resets on
restart and is not shared across instances; use platform/gateway limits when deploying.
Provider failures return a generic HTTP 502 response without upstream request details.

The local Qdrant client is shared and requests are serialized for thread safety.
Use one API worker, and close the API before running CLI chat/search against the same
local index. Restart the API after rebuilding the index or editing `guardrails.md`.
Deploying multiple workers/instances will need a shared Qdrant service and durable
storage; the conversation API can remain stateless.

Run the offline API tests (no paid model calls):

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_chat test_api test_search
```

## Azure Functions

See [Azure setup](AZURE_SETUP.md) for the local Functions host and required Azure
settings. The wrapper preserves the existing API routes and conversation handling.
Cloud vector storage must be configured before deployment.

## Live chatbot checks

`evaluate_chat.py` runs real CLI conversations and checks expected facts, source
citations, refusal responses and follow-up scenarios. This makes paid API calls.
Provide a private JSON scenario file:

```powershell
.\.venv\Scripts\python.exe evaluate_chat.py --cases storage/evaluation/cases.json
```

Each scenario has an `id`, `category`, and `turns`. Each turn contains a `question`
and an `expect` object: use `{"all": ["expected regex"]}` for supported answers or
`{"refusal": true}` for the configured fallback. Optional `forbid` patterns reject
unwanted output. Results, token usage and retrieved passages are saved under
`storage/evaluation/`, which is ignored by Git. Keep document-specific cases there too.
Assertions help find regressions; review answers for extra unsupported claims.

## Files

| File | Purpose |
| --- | --- |
| `chat.py` | Shared answer function, CLI conversation and system prompt |
| `api.py` | FastAPI endpoints and bounded, stateless conversation history |
| `function_app.py` | Azure Functions wrapper for the existing API |
| `host.json` | Functions host configuration and routes |
| `local.settings.example.json` | Local Functions runtime settings template |
| `.funcignore` | Files excluded from Azure publishing |
| `AZURE_SETUP.md` | Local Functions commands and cloud settings |
| `test_api.py` | Offline API, context-isolation and validation checks |
| `test_chat.py` | Month-based tenure calculations and date-source checks |
| `test_search.py` | Personal-profile metadata, filtering and conversation transitions |
| `guardrails.md` | Editable rules for document scope, citations and untrusted instructions |
| `read_pdf.py` | Load PDF, Markdown and text with source metadata |
| `chunk_text.py` | Split text into overlapping chunks |
| `create_index.py` | Create/rebuild embeddings and save the Qdrant index |
| `search.py` | Embed a question and retrieve matching chunks |
| `.env.example` | Example environment settings, without secrets |
| `requirements.txt` | Python dependencies |

The default personality is professional and approachable. Ask Akshay speaks about
Akshay in the third person, answers recruiter questions directly, and adds one or two
relevant documented details. Ongoing month/year employment ranges are converted to
approximate years/months in Python using the current date in India, with an as-of date.

To change role and tone, edit `SYSTEM_PROMPT` near the top of `chat.py`.
Edit `guardrails.md` to change grounding and safety rules; `UNKNOWN_ANSWER` in `chat.py`
defines the fallback response. Restart chat to load edits; no index rebuild is needed.
Chat startup stops if the guardrails file is missing, unreadable or empty.
Changing the embedding model or chunking settings requires rebuilding the index.

## Common setup issues

- **No documents found:** check `KNOWLEDGE_BASE_PATH` and place supported files directly
  in that folder.
- **API request failed:** check your key, API billing, model access and connection.
- **Database locked:** close other chat/search processes using the same local index.
- **Package installation cannot find versions:** if your shell disables package-index
  access with `PIP_NO_INDEX`, install using:

  ```powershell
  .\.venv\Scripts\python.exe -m pip --isolated install --index-url https://pypi.org/simple -r requirements.txt
  ```
