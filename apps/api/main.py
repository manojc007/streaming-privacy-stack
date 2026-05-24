import logging

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from sse_starlette.sse import EventSourceResponse

from presidio_service import redact, restore
from anthropic_stream import stream_anthropic

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("api")

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str
    history: list[dict] = []


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/chat")
async def chat(req: ChatRequest, request: Request):
    anonymised_text, pii_map = redact(req.message)
    log.info("user message (raw len=%d)        : %r", len(req.message), req.message)
    log.info("sent to Anthropic (anonymised)   : %r", anonymised_text)
    log.info("pii_map placeholders             : %s", list(pii_map.keys()))

    messages = req.history + [{"role": "user", "content": anonymised_text}]

    async def event_generator():
        try:
            async for chunk in stream_anthropic(messages):
                yield {"event": "delta", "data": restore(chunk, pii_map)}
            yield {"event": "done", "data": ""}
        except Exception as e:
            log.exception("stream failed")
            yield {"event": "error", "data": str(e)}

    return EventSourceResponse(event_generator())
