# Client integration handoff: Ask Akshay

## Goal and current behavior

Embed **Ask Akshay** as a chat widget in the portfolio. The assistant is professional
and approachable, speaks about Akshay in the third person, and answers from the
indexed documents. Recruiter answers lead with the requested information and add
relevant documented work details. Tenure is calculated by the backend with an as-of date.

Suggested opening text, displayed locally without an API call:

> Hi! I'm Akshay's portfolio assistant. Ask me about his experience, projects, or skills.

The client app and its proxy route still need to be implemented. This repository
provides the chatbot API; it does not contain the portfolio UI.

## Recommended connection

```text
Browser chat widget
  -> Portfolio backend: POST /api/portfolio-chat (route to add in the client app)
  -> Chatbot API: POST /chat (already implemented)
  -> OpenAI + the server's Qdrant index
```

Keep these settings on the **portfolio server**, outside the browser bundle:

```dotenv
CHAT_API_BASE_URL=http://127.0.0.1:8000
CHAT_API_ACCESS_KEY=the-same-value-as-the-chatbot-API_ACCESS_KEY
```

On the chatbot server, set `API_ACCESS_KEY` to the matching value. Its
`OPENAI_API_KEY` stays on the chatbot server; the browser never needs either key.
Use a reachable HTTPS chatbot URL in production; localhost is for development.

Implement the portfolio proxy using the client app's existing server framework:

1. Accept the request contract below and validate its fields/limits.
2. Forward it to `${CHAT_API_BASE_URL}/chat` with `Content-Type: application/json`
   and `Authorization: Bearer ${CHAT_API_ACCESS_KEY}`.
3. Return the upstream JSON and HTTP status. Preserve `Retry-After` on HTTP 429.
4. Disable response caching and apply public visitor/body-size/abuse limits at this
   route or the hosting gateway. Do not log API keys or full chat bodies.
5. Return a generic error if the chatbot service cannot be reached. Do not retry
   generation requests automatically; retries can generate another billed answer.

No conversation state is required in the proxy. Do not put a shared conversation
array in a server module or mix history from different visitors.

## Local backend startup

From the chatbot repository, with `.env` configured and the index already built:

```powershell
.\.venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000 --workers 1
```

- API docs: `http://127.0.0.1:8000/docs`.
- `GET /health` returns `{"status":"ok"}` after successful startup. It does not make
  a model request or verify the provider's billing/availability.
- Use one worker with the current local database. Stop the API before running CLI
  chat/search against the same index. Restart it after index rebuilds or rule edits.

For direct browser-to-API local development, use `http://127.0.0.1:8000/chat` instead
of the proxy URL, leave `API_ACCESS_KEY` blank, and include the browser's exact origin
in the chatbot's `CORS_ORIGINS`. Defaults include `http://localhost:3000` and
`http://localhost:5173`; `localhost` and `127.0.0.1` are different origins.
Use the protected proxy arrangement for the public portfolio. CORS is not authentication.

## API contract

### Request: POST /chat

```json
{
  "message": "How long has Akshay worked at GrapeCity?",
  "history": []
}
```

For a follow-up, `history` contains earlier, completed conversation messages in order:

```json
{
  "message": "What kind of work did he do there?",
  "history": [
    {"role": "user", "content": "Which company is listed as his current employer?"},
    {"role": "assistant", "content": "The previous answer returned by the API."}
  ]
}
```

The second example illustrates the shape; use the actual previous answer, not the
placeholder text. Do not put the current question in history as well as `message`.

| Field | Requirement |
| --- | --- |
| `message` | Required nonblank string; maximum 2,000 characters |
| `history` | Optional array, default `[]`; at most 10 messages |
| History `role` | Exactly `user` or `assistant` |
| History `content` | Nonblank string; at most 4,000 characters per message |
| Total history content | At most 12,000 characters |
| Extra fields | Rejected, including `context`, `sources`, `system`, or session IDs |

Only send `role` and `content` for historical messages. The API does not accept
client-provided document passages, system instructions, or guardrails.

### Response: HTTP 200

```json
{
  "answer": "A document-grounded answer with a citation. [1]",
  "sources": [
    {"id": 1, "source": "resume.pdf", "page": 1}
  ]
}
```

This is an illustrative response shape. `answer` is text and may contain Markdown.
For Markdown/text documents, `page` is `null`. Sources describe retrieved passages;
not every returned source is necessarily used in the answer. An unsupported question
can still return HTTP 200 with the configured missing-information response.

## Conversation history ownership

Use **stateless requests** for this version:

- Keep completed exchanges in the widget's own client state, initially in memory.
- For each request, send the new question plus a recent history suffix within the limits.
- The backend retrieves fresh passages each time. Do not resend retrieved chunks or sources.
- After success, append the user question and returned answer to local conversation state.
  Keep `sources` alongside that answer for rendering, outside the API history payload.
- The response does not return an updated history or a session ID.
- A failed/pending request is not a completed exchange. Retry it without duplicating history.
- "New chat" clears client exchanges and citation state. Reload also clears in-memory history.

If persistent/cross-device chats are needed later, add authenticated session IDs backed
by a shared database. Server sessions change where history lives, not automatically
how many context tokens the model needs.

## Minimal browser fetch helper

The following plain JavaScript targets the **portfolio proxy route to implement**.
For local direct testing only, change `CHAT_ENDPOINT` to the chatbot's `/chat` URL.
It keeps whole, recent exchanges instead of silently truncating factual text.

```js
const CHAT_ENDPOINT = "/api/portfolio-chat";
const characters = (text) => Array.from(text).length;

// exchanges: [{ message, answer, sources }], containing only successful replies.
function buildHistory(exchanges) {
  const history = [];
  let total = 0;
  for (let i = exchanges.length - 1; i >= 0; i--) {
    const pair = [
      { role: "user", content: exchanges[i].message },
      { role: "assistant", content: exchanges[i].answer },
    ];
    const size = pair.reduce((sum, item) => sum + characters(item.content), 0);
    if (pair.some((item) => characters(item.content) > 4000)) break;
    if (history.length + 2 > 10 || total + size > 12000) break;
    history.unshift(...pair);
    total += size;
  }
  return history;
}

async function askPortfolio(message, exchanges, signal) {
  const question = message.trim();
  if (!question || characters(question) > 2000) {
    throw new Error("Enter a question of 1–2,000 characters.");
  }
  const response = await fetch(CHAT_ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    cache: "no-store",
    body: JSON.stringify({ message: question, history: buildHistory(exchanges) }),
    signal,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(
      typeof data?.detail === "string" ? data.detail : "Unable to complete the request."
    );
    Object.assign(error, {
      status: response.status,
      retryAfterSeconds: Number(response.headers.get("Retry-After")) || null,
    });
    throw error;
  }
  if (typeof data?.answer !== "string" || !Array.isArray(data.sources)) {
    throw new Error("The chat service returned an unexpected response.");
  }
  return data;
}
```

On submit, trim the question, call `askPortfolio(question, exchanges)`, then append
`{ message: question, answer: reply.answer, sources: reply.sources }` after success.
Do not put keys in this function. If the newest exchange cannot fit history limits,
`buildHistory` sends an empty history; it does not alter the visible conversation.

## Widget behavior and citations

- Use a chat panel/button titled **Ask Akshay** and the greeting above.
- Disable additional sends while one request is pending, and show a loading indicator.
  The API returns one complete JSON response; streaming/SSE is not implemented.
- Render model text as plain text or safely rendered Markdown with raw HTML disabled.
  Never assign model output to `innerHTML` directly.
- Resolve `[1]`, `[2]`, etc. against that answer's own `sources` array. IDs restart
  for every answer and are not global document/chunk IDs.
- Show filename and PDF page when present. There are no PDF/download URLs in this API;
  do not invent links into `storage/` or `knowledge-base/`. A public resume link would
  need a separately configured, approved URL in the portfolio.
- If listing all metadata, label it "Retrieved sources". Preserve source IDs even if
  multiple passages share the same filename/page.
- Exclude the greeting, loading/error messages and source UI metadata from history.

## Error handling

| Situation | Client behavior |
| --- | --- |
| 401 | Proxy/API key configuration problem; show a generic unavailable message |
| 422 | Check message/history limits and schema; do not show the raw validation body |
| 429 | Respect `Retry-After` when available; show a wait message and disable immediate retry |
| 502 | Upstream generation failed; show an explicit retry option without changing history |
| Network/proxy failure | Keep the draft and allow manual retry; no automatic retry loop |
| Abort/cancel | Clear the pending UI; cancellation does not guarantee server/provider work stops |

The proxy must forward `Retry-After` for the browser to read it. Direct cross-origin
browser calls cannot currently read that header because the chatbot's CORS configuration
does not expose it; use a generic wait message if it is unavailable.

The chatbot limit defaults to 20 attempts per rolling minute across the entire API
process. It is not a per-visitor or shared multi-instance limit; enforce public visitor
limits in the portfolio backend/gateway too.

## Client acceptance checks

1. The widget obtains an answer and sources from the API without browser-visible keys.
2. A follow-up sends the previous completed exchange and stays in the same conversation.
3. A missing/unrelated question displays the backend's refusal without adding invented facts.
4. New chat clears history, and two visitors never share conversation state.
5. Source labels resolve per answer, including `page: null` and repeated filenames.
6. Loading, validation failures, rate limits and manual retries preserve message order.
7. Requests contain only `message` and optional `history` with `role`/`content` entries.
8. Production traffic uses the portfolio proxy and HTTPS; the proxy route is implemented
   in the client app before using the fetch helper's default URL.
