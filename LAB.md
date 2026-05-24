# Day 2 Lab — Streaming Chat Skeleton with Presidio

> Drop in repo root as `LAB.md`. Hand to Claude Code as build spec.

---

## Goal

Build a minimal full-stack chat app: Next.js 15 frontend → FastAPI backend → Anthropic streaming API, with Presidio round-trip PII redaction. Token-by-token streaming visible in the browser. PII never reaches the LLM. By end of day you have a deployable streaming foundation every later day will build on (the frontend skeleton for the eventual product).

## Acceptance criteria

- [ ] Monorepo with `apps/api` (FastAPI) and `apps/web` (Next.js 15)
- [ ] `/chat` endpoint streams via SSE using FastAPI's native `EventSourceResponse`
- [ ] Next.js consumes the stream via `fetch` + `ReadableStream` (not `EventSource`)
- [ ] Presidio analyses + anonymises user input before LLM call
- [ ] PII restored in the streaming response on the trusted server side
- [ ] 30-second screen recording shows: user enters PII-containing message, browser displays restored response, server logs show anonymised text sent to Anthropic
- [ ] README documents the round-trip pattern with a diagram
- [ ] Repo pushed to GitHub

---

## Repo structure

```
streaming-stack-day2/
├── CLAUDE.md
├── README.md
├── LAB.md                    ← this file
├── docs/
│   └── streaming-privacy.md  ← reading material
├── apps/
│   ├── api/                  ← FastAPI backend
│   │   ├── main.py
│   │   ├── presidio_service.py
│   │   ├── anthropic_stream.py
│   │   ├── requirements.txt
│   │   └── .env.example
│   └── web/                  ← Next.js 15 frontend
│       ├── app/
│       │   ├── api/chat/route.ts    ← BFF proxy
│       │   ├── page.tsx             ← chat UI
│       │   └── layout.tsx
│       ├── lib/
│       │   └── stream.ts            ← SSE consumer
│       ├── package.json
│       ├── next.config.js
│       ├── tsconfig.json
│       └── .env.local.example
├── scripts/
│   └── dev.sh                ← starts both apps
└── .gitignore
```

---

## Step 1 — FastAPI backend

### `apps/api/main.py`

Single-file FastAPI app exposing `POST /chat`. Behaviour:

```python
from fastapi import FastAPI, Request
from fastapi.responses import EventSourceResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from presidio_service import redact, restore
from anthropic_stream import stream_anthropic

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

class ChatRequest(BaseModel):
    message: str
    history: list[dict] = []

@app.post("/chat")
async def chat(req: ChatRequest, request: Request):
    # 1. Redact PII
    anonymised_text, pii_map = redact(req.message)
    # 2. Build messages with anonymised content
    messages = req.history + [{"role": "user", "content": anonymised_text}]
    # 3. Stream response, restoring PII per chunk
    async def event_generator():
        try:
            async for chunk in stream_anthropic(messages):
                restored = restore(chunk, pii_map)
                yield {"event": "delta", "data": restored}
            yield {"event": "done", "data": ""}
        except Exception as e:
            yield {"event": "error", "data": str(e)}
    return EventSourceResponse(event_generator())

@app.get("/health")
async def health():
    return {"status": "ok"}
```

Key requirements:
- Use FastAPI's native `EventSourceResponse` from `fastapi.responses` (0.135+). If `from fastapi.responses import EventSourceResponse` fails, fall back to `sse_starlette.sse.EventSourceResponse` but flag this in the README.
- Wrap the streaming generator in try/except so client disconnects don't crash the worker.
- Set CORS to allow `localhost:3000` only.

### `apps/api/presidio_service.py`

```python
from presidio_analyzer import AnalyzerEngine
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

_analyzer = AnalyzerEngine()
_anonymizer = AnonymizerEngine()

def redact(text: str) -> tuple[str, dict[str, str]]:
    """
    Returns (anonymised_text, pii_map).
    pii_map: {placeholder: original} for restoration.
    Placeholders use the format <ENTITY_TYPE_N>.
    """
    results = _analyzer.analyze(text=text, language="en")
    # Build placeholders deterministically: PERSON_1, PERSON_2, LOCATION_1, ...
    type_counters: dict[str, int] = {}
    mapping: dict[str, str] = {}
    operators: dict[str, OperatorConfig] = {}
    for r in sorted(results, key=lambda x: x.start):
        type_counters[r.entity_type] = type_counters.get(r.entity_type, 0) + 1
        placeholder = f"<{r.entity_type}_{type_counters[r.entity_type]}>"
        original = text[r.start:r.end]
        mapping[placeholder] = original
        operators[r.entity_type] = OperatorConfig("replace", {"new_value": placeholder})
    if not results:
        return text, {}
    anonymised = _anonymizer.anonymize(text=text, analyzer_results=results, operators=operators)
    return anonymised.text, mapping

def restore(chunk: str, pii_map: dict[str, str]) -> str:
    """Replace placeholders with original PII. Safe on partial chunks (no-op if placeholder absent)."""
    if not pii_map:
        return chunk
    for placeholder, original in pii_map.items():
        chunk = chunk.replace(placeholder, original)
    return chunk
```

Note: the simple `restore` is fine for Day 2. It works as long as placeholders don't span chunk boundaries — and Anthropic almost never splits text mid-token, so this is rare in practice. The stretch goal below handles the edge case.

### `apps/api/anthropic_stream.py`

```python
import os
from anthropic import AsyncAnthropic

_client = AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

async def stream_anthropic(messages: list[dict]):
    """Yield text deltas from a Claude streaming response."""
    async with _client.messages.stream(
        model="claude-sonnet-4-5-20250929",  # or use a Haiku for cheaper Day 2
        max_tokens=1024,
        messages=messages,
        system="You are a helpful assistant.",
    ) as stream:
        async for event in stream:
            if event.type == "content_block_delta":
                yield event.delta.text
```

### `apps/api/requirements.txt`

```
fastapi>=0.135.0
uvicorn[standard]
pydantic>=2.0
anthropic
presidio-analyzer
presidio-anonymizer
python-dotenv
```

Note: Presidio needs spaCy models. Add to setup script:
```bash
python -m spacy download en_core_web_lg
```

---

## Step 2 — Next.js 15 frontend

### `apps/web/app/api/chat/route.ts` (BFF proxy)

Thin Next.js route handler that forwards to the FastAPI backend. Keeps API keys server-side. For Day 2 it's a passthrough; on Day 13+ it adds session auth.

```typescript
export const dynamic = 'force-dynamic';

export async function POST(req: Request) {
  const body = await req.json();
  const upstream = await fetch(`${process.env.API_URL}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  // Pipe the SSE stream straight back to the browser
  return new Response(upstream.body, {
    headers: {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache, no-transform',
      'X-Accel-Buffering': 'no',
    },
  });
}
```

### `apps/web/lib/stream.ts`

```typescript
export async function* streamChat(message: string, history: any[] = []) {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, history }),
  });
  if (!res.body) throw new Error('No response body');

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const messages = buffer.split('\n\n');
    buffer = messages.pop() ?? '';
    for (const msg of messages) {
      const lines = msg.split('\n');
      const event = lines.find(l => l.startsWith('event:'))?.slice(6).trim();
      const data = lines.find(l => l.startsWith('data:'))?.slice(5).trim();
      if (event === 'delta' && data) yield data;
      if (event === 'done') return;
      if (event === 'error') throw new Error(data ?? 'Unknown error');
    }
  }
}
```

### `apps/web/app/page.tsx`

A minimal chat UI. State: messages array, input value, streaming flag. Submit handler calls `streamChat`, appends each delta to the latest assistant message.

Use `'use client'` directive. Use React state, no extra state library. Tailwind for styling (already in Next.js starter). Make it look intentional — clean two-column message list with subtle role labels.

Functional requirements:
- Text input + send button
- Messages render in chronological order, role-labelled
- During streaming, the in-progress assistant message updates token-by-token
- Disable input while streaming
- Show a small "thinking..." indicator before the first token arrives
- Handle errors gracefully (toast or inline error)

### `apps/web/.env.local.example`

```
API_URL=http://localhost:8000
```

### `apps/web/package.json` essentials

```json
{
  "dependencies": {
    "next": "^15.0.0",
    "react": "^19.0.0",
    "react-dom": "^19.0.0"
  },
  "devDependencies": {
    "@types/node": "^22.0.0",
    "@types/react": "^19.0.0",
    "typescript": "^5.5.0",
    "tailwindcss": "^4.0.0",
    "autoprefixer": "^10.4.0",
    "postcss": "^8.4.0"
  }
}
```

---

## Step 3 — Dev script

### `scripts/dev.sh`

```bash
#!/usr/bin/env bash
set -e

# Start FastAPI in background
(cd apps/api && python -m uvicorn main:app --reload --port 8000) &
API_PID=$!

# Start Next.js
(cd apps/web && npm run dev) &
WEB_PID=$!

# Cleanup on exit
trap "kill $API_PID $WEB_PID 2>/dev/null" EXIT
wait
```

---

## Step 4 — Smoke test

After both apps are running:

1. Open `http://localhost:3000`
2. Type: "Onboard John Smith, starts Monday at Westmead Hospital"
3. Verify:
   - The response streams token-by-token in the browser
   - The response references "John Smith" and "Westmead Hospital" by name (Presidio restored them)
   - The FastAPI logs show the anonymised text (`<PERSON_1>`, `<LOCATION_1>`) was sent to Anthropic, NOT the original

The third bullet is the proof PII redaction worked. Add a print statement in `main.py` after `redact()` to log the anonymised text — make this visible in your screen recording.

---

## Definition of done

1. Smoke test passes — token-by-token streaming visible, PII redacted server-side, restored client-side.
2. 30-second screen recording in `README.md` showing:
   - Type PII-containing message
   - See streaming response with PII restored
   - Show FastAPI logs proving Anthropic only saw anonymised text
3. README explains the round-trip pattern with a mermaid or ASCII diagram.
4. Repo pushed to GitHub.
5. LOC under 800 lines (excluding `package-lock.json` and similar generated files). If over, you over-engineered.

---

## Stretch (only if time after definition of done)

- [ ] Custom Presidio recogniser for healthcare patterns (MRN, NHI numbers) — pattern matching with `PatternRecognizer`
- [ ] Handle the partial-chunk placeholder case in `restore()`: buffer chunks until any `<` has a matching `>`, then flush
- [ ] Heartbeat events every 15s during long LLM calls (prevents proxy timeouts)
- [ ] Auth on the Next.js route handler (NextAuth dev provider is enough)
- [ ] Replay mode: store the SSE event log; allow re-rendering a past conversation from disk
- [ ] Compare Haiku vs Sonnet first-token latency in the same UI (toggle in dev)

---

## Workflow with Claude Code

1. **You** read `docs/streaming-privacy.md` once. Internalise the round-trip pattern.
2. **Claude Code** scaffolds the monorepo. Reviews each file before moving on.
3. **Claude Code** implements `apps/api/` first (easier to smoke-test in isolation with curl).
4. **You** smoke-test the API with curl — verify SSE format, verify Presidio redaction in logs.
5. **Claude Code** implements `apps/web/`. You verify the streaming UI works end-to-end.
6. **You** record the demo, write the README, commit, push.

You own: the round-trip-pattern diagram in README, the screen recording, the "what I learned" interpretation. Claude Code handles the boilerplate.

---

## Notes for the sprint

- This frontend becomes the **analyst-facing UI** for the capstone. Don't over-style; that's Day 15's job. Make it functional, clean, deployable.
- This API becomes the **base API surface** for the capstone. Day 9 (Pydantic AI) refactors the typing; Day 12 hardens security; Day 16 deploys it. Keep it minimal here.
- Presidio is back on Day 12 with prompt-injection defences and audit logging. Today is the basic round-trip pattern only.
