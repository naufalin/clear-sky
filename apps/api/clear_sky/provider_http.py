from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from anyio import CancelScope
from httpx2 import AsyncByteStream
from openai import AsyncStream


class ShieldedResponseBody(AsyncByteStream):
    def __init__(self, body: AsyncByteStream) -> None:
        self.body = body

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self.body.__aiter__()

    async def aclose(self) -> None:
        # HTTPX marks the response closed before it awaits transport cleanup.
        with CancelScope(shield=True):
            await self.body.aclose()


@asynccontextmanager
async def provider_stream[Event](stream: AsyncStream[Event]) -> AsyncIterator[None]:
    body = stream.response.stream
    if isinstance(body, AsyncByteStream):
        stream.response.stream = ShieldedResponseBody(body)
    try:
        yield
    finally:
        with CancelScope(shield=True):
            await stream.close()
