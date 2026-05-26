# Streaming Privacy Stack

A minimal full-stack chat app where PII is redacted before reaching the LLM and restored on the trusted server side before reaching the user. Streams token-by-token over Server-Sent Events.

## Demo

![Streaming Privacy Stack demo](docs/demo.png)

The screenshot shows a user message containing PII — "Onboard John Smith, starts Monday at Westmead Hospital" — and the assistant's reply with names, dates, and organisations restored in the browser. On the FastAPI side, the same request logs:

```
user message (raw len=54)        : 'Onboard John Smith, starts Monday at Westmead Hospital'
sent to Anthropic (anonymised)   : 'Onboard <PERSON_1>, starts <DATE_TIME_1> at <ORGANIZATION_1>'
pii_map placeholders             : ['<PERSON_1>', '<DATE_TIME_1>', '<ORGANIZATION_1>']
```

Only the placeholders ever crossed the network to Anthropic; the names were restored on the trusted server before any SSE chunk reached the browser.

## The round-trip pattern

```
Browser              Next.js BFF              FastAPI                Anthropic
   │                     │                       │                       │
   │ POST /api/chat      │                       │                       │
   │  "...John Smith..." │                       │                       │
   ├────────────────────>│                       │                       │
   │                     │ POST /chat            │                       │
   │                     ├──────────────────────>│                       │
   │                     │                       │ Presidio.redact()     │
   │                     │                       │   -> "<PERSON_1>..."  │
   │                     │                       │   + pii_map (memory)  │
   │                     │                       │                       │
   │                     │                       │ stream("<PERSON_1>")  │
   │                     │                       ├──────────────────────>│
   │                     │                       │ token: "<PERSON_1>"   │
   │                     │                       │<──────────────────────┤
   │                     │                       │ Presidio.restore()    │
   │                     │ SSE: "John Smith"     │   -> "John Smith"     │
   │                     │<──────────────────────┤                       │
   │ SSE: "John Smith"   │                       │                       │
   │<────────────────────┤                       │                       │
```

Key invariants:

- The PII map exists only inside one request's local scope. It is never written to disk and never crosses a network boundary.
- The browser only ever talks to the Next.js BFF; the Anthropic API key lives on the FastAPI server.
- Restoration happens **before** the chunk is yielded back to the BFF, so placeholders only exist on the Anthropic-facing edge — even the proxy sees restored text.

## Architecture

```
apps/
  api/                       FastAPI backend (Python 3.11+)
    main.py                  POST /chat (SSE), GET /health
    presidio_service.py      redact() and restore()
    anthropic_stream.py      AsyncAnthropic streaming wrapper
  web/                       Next.js 15 frontend (React 19, Tailwind 4)
    app/page.tsx             Chat UI
    app/api/chat/route.ts    BFF passthrough to FastAPI
    lib/stream.ts            SSE consumer (fetch + ReadableStream)
scripts/
  dev.sh                     Starts both apps
```

## Running it

Requirements: Python 3.11+, Node 20+, an Anthropic API key.

**Backend**

```bash
cd apps/api
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m spacy download en_core_web_lg
cp .env.example .env
# add ANTHROPIC_API_KEY to .env
python -m uvicorn main:app --reload --port 8000
```

**Frontend**

```bash
cd apps/web
cp .env.local.example .env.local
npm install
npm run dev
```

Open <http://localhost:3000>.

**Both at once**

```bash
./scripts/dev.sh
```

This boots FastAPI and Next.js in the background and redirects their output to log files so the two streams don't interleave:

```
api log: /tmp/spstack-api.log    # uvicorn — shows redacted prompts and pii_map
web log: /tmp/spstack-web.log    # next.js — compile and request output
```

Follow either with `tail -f`. Ctrl+C on the `dev.sh` terminal stops both processes via its exit trap.

## Smoke test

```bash
curl -N -X POST http://localhost:8000/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Onboard John Smith, starts Monday at Westmead Hospital"}'
```

You should see SSE `event: delta` frames with the names restored. The uvicorn log should show:

```
sent to Anthropic (anonymised) : 'Onboard <PERSON_1>, starts <DATE_TIME_1> at <ORGANIZATION_1>'
pii_map placeholders           : ['<PERSON_1>', '<DATE_TIME_1>', '<ORGANIZATION_1>']
```

## Implementation notes

A handful of things were not obvious and might trip up anyone reading the code:

- **Presidio's default config drops `ORG` entities.** The spaCy NLP engine config has `ORG` in `labels_to_ignore`, so hospital and company names never reach the recognizer chain. `presidio_service.py` overrides `ner_model_configuration` to let `ORG` through and adds a small `OrganizationRecognizer` that surfaces it as `ORGANIZATION`.
- **`AnonymizerEngine` collapses multiple instances of the same entity type.** Its `operators` dict is keyed by entity type, so `PERSON_1` and `PERSON_2` would both end up replaced with the *last* placeholder. `redact()` bypasses the engine and applies span replacements manually right-to-left.
- **`fastapi.responses.EventSourceResponse` is not the SSE class you'd expect.** The import succeeds in current FastAPI but resolves to a plain `StreamingResponse` that can't handle dict yields. The working SSE primitive is `sse_starlette.sse.EventSourceResponse`.
- **`sse_starlette` emits CRLF frame separators, not LF.** Parsers that split on `\n\n` silently fail in the browser; curl looks fine because the terminal hides `\r`. `lib/stream.ts` splits on `/\r?\n\r?\n/`.
- **SSE strips only one leading space after `data:` per spec.** Using `.trim()` on the value eats Anthropic's token-leading spaces and concatenates the output.

## Out of scope

This is a foundation. Intentionally not here:

- Auth (browser session, route handler protection)
- Prompt-injection defences in the redaction pipeline
- Audit logging of redacted/restored pairs
- Healthcare-specific recognisers (MRN, NHI, etc.)
- Heartbeat events for long LLM calls behind proxies
