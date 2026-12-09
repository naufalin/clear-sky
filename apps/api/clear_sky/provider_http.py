from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

from anyio import CancelScope
from httpx2 import AsyncByteStream
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncStream, OpenAIError

PROVIDER_STREAM_ERROR = "The provider reported an error while generating the reply."

HTTP_FAILURES = {
    400: "The provider rejected the request",
    401: "The provider rejected the API key",
    402: "The provider requires more credits or a higher spending limit",
    403: "The provider denied access to this request",
    404: "The provider could not find this model or route",
    408: "The provider timed out",
    422: "The provider could not process this request",
    429: "The provider rate-limited this request",
}


def provider_http_failure(status: int) -> str:
    message = HTTP_FAILURES.get(status, "The provider could not complete the request")
    retry = " Wait before retrying." if status == 429 else ""
    return f"{message} (HTTP {status}).{retry}"


def provider_failure(error: OpenAIError) -> str:
    if isinstance(error, APIStatusError):
        return provider_http_failure(error.status_code)
    if isinstance(error, APITimeoutError):
        return "The provider timed out."
    if isinstance(error, APIConnectionError):
        return "Could not connect to the provider."
    return PROVIDER_STREAM_ERROR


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
async def provider_stream[Event](stream: AsyncStream[Event]) -> AsyncGenerator[None, None]:
    body = stream.response.stream
    if isinstance(body, AsyncByteStream):
        stream.response.stream = ShieldedResponseBody(body)
    try:
        yield
    finally:
        with CancelScope(shield=True):
            await stream.close()
