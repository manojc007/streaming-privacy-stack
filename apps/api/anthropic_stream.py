import os
from anthropic import AsyncAnthropic

_client = AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


async def stream_anthropic(messages: list[dict]):
    """Yield text deltas from a Claude streaming response."""
    async with _client.messages.stream(
        model="claude-opus-4-7",
        max_tokens=1024,
        messages=messages,
        system="You are a helpful assistant.",
    ) as stream:
        async for event in stream:
            if event.type == "content_block_delta" and getattr(event.delta, "text", None):
                yield event.delta.text
