# Day 2 — Streaming + Privacy Stack (Reading Material)

> Drop this in your repo as `docs/streaming-privacy.md`.

---

## 1. The shape of the problem

By the end of Day 1 you can retrieve. Now you need a way to surface those retrievals (and downstream LLM answers) to a user in real time, with PII protection baked in.

Three things to internalise before you touch code:

- **Streaming is non-negotiable.** LLM first-token latency is 500-1500ms. Full responses are 5-30s. Without streaming, your UI looks dead. Token-by-token rendering is what makes LLM apps feel "alive."
- **The browser must never see your API key.** Always proxy through a Backend-for-Frontend (BFF). This is the only acceptable pattern.
- **PII protection is a round-trip, not a filter.** Redact before LLM sees data; restore on the trusted side after. Single-side filters leak.

---

## 2. The streaming protocol: SSE

**Server-Sent Events** (SSE) is HTTP-native, unidirectional (server → client), text-only. Perfect for streaming LLM output.

**Why SSE over WebSockets:**
- Simpler. No upgrade handshake. Works through any HTTP proxy.
- Auto-reconnect baked into the browser's `EventSource` API.
- Unidirectional fits the use case (LLM streams; client just listens).
- Works through Cloud Run, Vercel, every reverse proxy.

**Why not native `EventSource` then:** the browser's `EventSource` only does GET. Most LLM apps need to POST the prompt + history. You use `fetch()` with `ReadableStream` instead.

**The format on the wire:**

```
data: {"type": "content_block_delta", "delta": {"text": "Hello"}}

data: {"type": "content_block_delta", "delta": {"text": " world"}}

event: done
data: {}

```

Each event is `field: value\n`, terminated by a blank line. Multiple fields per event are allowed. Common fields: `event` (name), `data` (payload), `id` (cursor for reconnect).

---

## 3. FastAPI: the 2026 native SSE pattern

FastAPI 0.135.0+ ships `EventSourceResponse` natively. Previously you needed `sse-starlette`; now it's first-party.

**Minimum viable streaming endpoint:**

```python
from fastapi import FastAPI
from fastapi.responses import EventSourceResponse  # 0.135+
import anthropic

app = FastAPI()
client = anthropic.Anthropic()

async def stream_anthropic(messages: list[dict]):
    async with client.messages.stream(
        model="claude-sonnet-4",
        max_tokens=1024,
        messages=messages,
    ) as stream:
        async for event in stream:
            if event.type == "content_block_delta":
                yield {"event": "delta", "data": event.delta.text}
        yield {"event": "done", "data": ""}

@app.post("/chat")
async def chat(req: ChatRequest):
    return EventSourceResponse(stream_anthropic(req.messages))
```

**Three things people get wrong:**

1. **Forgetting `async`.** SSE is push-based; sync generators block the worker. Use async throughout.
2. **Not handling client disconnect.** When the user closes the tab mid-stream, you keep paying for tokens. Wrap the generator and catch `asyncio.CancelledError`.
3. **Buffering.** Some reverse proxies buffer responses, defeating streaming. Set `X-Accel-Buffering: no` and use `media_type="text/event-stream"`.

---

## 4. Next.js 15: streaming from the browser

The browser side is more delicate than the server side.

**Why not `EventSource`:**
- GET-only (you need POST for prompts and history)
- No custom headers (you need auth tokens)
- No request body

**The pattern:** `fetch()` returns a `Response` with a `ReadableStream`. Read it manually.

```typescript
async function* streamChat(messages: Message[]) {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages }),
  });
  if (!res.body) throw new Error('No body');

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // SSE messages are separated by blank lines
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      if (part.startsWith('data: ')) {
        yield part.slice(6);
      }
    }
  }
}
```

**Two common bugs:**

1. **Forgetting `stream: true` on the decoder.** Without it, multi-byte UTF-8 characters at chunk boundaries break.
2. **Not buffering across chunks.** A single SSE message might span two reads. Always keep a buffer.

---

## 5. The BFF pattern (Backend-for-Frontend)

**Rule: the browser never holds an LLM API key.**

```
Browser  →  Next.js API route (BFF)  →  FastAPI backend  →  Anthropic API
                 (auth check)            (Presidio, retrieval, RAG)
```

The BFF can be either Next.js API routes or your FastAPI backend directly — depending on architecture choice.

**For this sprint:** Next.js calls FastAPI calls Anthropic. The Next.js route is a thin proxy that adds session auth; FastAPI does the LLM work. Cleaner separation, easier to deploy frontend and backend independently.

**Auth (minimum viable):**
- Next.js verifies session cookie / JWT
- Next.js forwards the request to FastAPI with an internal-only API key in headers
- FastAPI validates the internal key, never accepts requests directly from browsers

This is overkill for Day 2. The discipline establishes patterns you'll need at deployment.

---

## 6. Presidio: PII protection done right

Microsoft Presidio is the open-source PII detection + anonymisation library. Two components:

- **Analyzer** — finds PII in text (NER + regex + ML classifiers)
- **Anonymizer** — replaces, masks, encrypts, or hashes found PII

**The round-trip pattern (the only correct pattern for LLM apps):**

```
User input: "Onboard John Smith, starts Monday at Westmead Hospital"
       ↓
Analyzer finds: PERSON=John Smith, LOCATION=Westmead Hospital
       ↓
Anonymizer replaces: "Onboard <PERSON_1>, starts Monday at <LOCATION_1>"
       ↓
LLM call with anonymised text
       ↓
LLM response (also anonymised): "I'll set up <PERSON_1>'s account at <LOCATION_1>..."
       ↓
Restore on trusted side: "I'll set up John Smith's account at Westmead Hospital..."
       ↓
Return to user
```

**Why round-trip, not one-way redact:**
- The LLM never sees the raw PII (compliance win)
- The user still sees readable output (UX win)
- The mapping `{<PERSON_1>: "John Smith"}` stays on the server (security win)

**Three things people get wrong:**

1. **Persisting the mapping.** Don't. It's a session-scoped dictionary, gone after the request. Persisting it creates a new attack surface.
2. **Forgetting to restore.** "Half-redacted" output ("Welcome <PERSON_1>!") is user-hostile and signals broken pipeline.
3. **Trusting Presidio 100%.** Default recognisers have ~95% recall. For healthcare contexts, add custom recognisers for MRN patterns, HPI numbers, etc. Day 12 hardens this further.

---

## 7. Presidio in FastAPI as middleware

You can wire Presidio per-request or as middleware. For LLM apps, middleware is cleaner.

```python
from fastapi import FastAPI, Request
from presidio_analyzer import AnalyzerEngine
from presidio_anonymizer import AnonymizerEngine

analyzer = AnalyzerEngine()
anonymizer = AnonymizerEngine()

@app.middleware("http")
async def presidio_middleware(request: Request, call_next):
    if request.url.path == "/chat":
        body = await request.json()
        # Analyse + anonymise user message
        results = analyzer.analyze(text=body["message"], language="en")
        anonymised = anonymizer.anonymize(text=body["message"], analyzer_results=results)
        # Store mapping in request state for response-side restoration
        request.state.pii_mapping = build_mapping(results, body["message"])
        body["message"] = anonymised.text
        # ... pass anonymised body downstream
    response = await call_next(request)
    # Restore PII in response stream (more involved — see lab)
    return response
```

In practice middleware is awkward for streaming responses. You'll typically wrap the Presidio round-trip *inside* your streaming generator rather than using FastAPI middleware. The lab does this.

---

## 8. Streaming + Presidio: the integration

Here's the subtle part. You can't restore PII on streaming chunks naively — the placeholder `<PERSON_1>` might be split across two chunks (`<PER` and `SON_1>`).

**The pattern:**

```python
async def stream_with_pii_restore(messages, pii_mapping):
    buffer = ""
    async for chunk in stream_anthropic(messages):
        buffer += chunk
        # Only emit chunks where no placeholder is mid-word
        if "<" in buffer and ">" not in buffer:
            continue  # Wait for the closing bracket
        # Restore PII in buffer
        for placeholder, original in pii_mapping.items():
            buffer = buffer.replace(placeholder, original)
        yield buffer
        buffer = ""
```

This is the right enough approach for Day 2. Production hardening (escape sequences, partial-token handling) comes on Day 12.

---

## 9. Cost and latency

| Layer | Latency | Cost |
|---|---|---|
| Presidio analyze (CPU) | 20-50ms per request | $0 (local) |
| Anonymizer | <10ms | $0 |
| Anthropic streaming first-token | 500-1500ms | $0.003/1k input tokens |
| Total user-perceived first-token | ~600-1600ms | ~$0.005 per chat turn |

Most of the latency is the LLM, not Presidio. People over-optimise Presidio and under-optimise the LLM choice.

---

## 10. Production gotchas

**CORS.** Browser → API requests fail silently on misconfigured CORS. Set `allow_origins` explicitly; never use `["*"]` with credentials.

**Reverse-proxy buffering.** Cloud Run, Nginx, CloudFront all buffer by default. Set `X-Accel-Buffering: no` header and verify with curl.

**Client disconnect.** User closes tab; backend keeps streaming. Wrap your generator in `try/except asyncio.CancelledError` to stop the LLM call and reclaim tokens.

**Heartbeats.** Long-lived SSE connections die after 30-60s of silence on some proxies. Send `: heartbeat\n\n` every 15s if no other events.

**SSE in dev tools.** Chrome shows SSE in Network tab → click request → EventStream tab. Use this when debugging.

**Anthropic streaming model selection.** Haiku for fast, low-cost. Sonnet for reasoning. Stream Sonnet 4 for chat, Haiku for autocomplete-style.

---

## 11. Decision matrix

| Use case | Streaming? | Presidio? |
|---|---|---|
| Internal Q&A over public docs | Yes | No (no PII in public docs) |
| Healthcare patient summarisation | Yes | **Required** |
| Code review agent | Yes | Optional (if code might contain customer data) |
| Backend job ("nightly summary email") | No | Yes |
| Realtime voice agent | Yes + WebSocket | Yes |

---

## 12. References

- FastAPI 0.135+ release notes — `EventSourceResponse` introduction
- Next.js 15 docs — Route Handlers and streaming
- Microsoft Presidio docs (`microsoft.github.io/presidio`)
- LiteLLM Presidio tutorial (`docs.litellm.ai/docs/tutorials/presidio_pii_masking`) — for the gateway-default 2026 pattern
- MDN — Server-Sent Events specification
- Anthropic Streaming API docs

---

**Internalise once. Day 2 wires this up. Day 12 hardens it.**
