import asyncio
import json
import re
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar, DefaultCookiePolicy
from urllib.parse import urlsplit

import httpx2
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import TextContent
from pydantic import BaseModel, JsonValue
from referencing import Registry
from referencing.exceptions import Unresolvable

LEARN_ENDPOINT = "https://learn.microsoft.com/api/mcp"
MAX_RESULT_CHARS = 12_000
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_SELECTED_TOOLS = 8


class McpFailure(ValueError):
    pass


def endpoint(value: str, allowed: set[str]) -> str:
    url = urlsplit(value)
    if (
        not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/[a-zA-Z0-9_.~/-]*", value)
        or not url.hostname
        or not re.search(r"[a-zA-Z]", url.hostname)
        or {".", ".."}.intersection(url.path.split("/"))
        or value not in allowed
    ):
        raise ValueError("Use an approved HTTPS MCP endpoint.")
    return value


def has_external_refs(data: JsonValue) -> bool:
    if isinstance(data, dict):
        return any(
            (
                key in ("$ref", "$dynamicRef", "$recursiveRef")
                and isinstance(value, str)
                and not value.startswith("#")
            )
            or has_external_refs(value)
            for key, value in data.items()
        )
    return isinstance(data, list) and any(has_external_refs(value) for value in data)


class McpTool(BaseModel):
    name: str
    description: str
    input_schema: dict[str, JsonValue]


class BoundMcpTool(BaseModel):
    server: str
    alias: str
    tool: McpTool


def supported_tool(name: str, description: str, schema: dict[str, JsonValue]) -> McpTool | None:
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name)
        or schema.get("type") != "object"
        or len(json.dumps(schema)) > 12_000
        or has_external_refs(schema)
    ):
        return None
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        return None
    return McpTool(name=name, description=description[:800], input_schema=schema)


class BoundedBody(httpx2.AsyncByteStream):
    def __init__(self, stream: httpx2.AsyncByteStream) -> None:
        self.stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self.stream:
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                raise McpFailure("The MCP response exceeded the size limit.")
            yield chunk

    async def aclose(self) -> None:
        await self.stream.aclose()


class BoundedTransport(httpx2.AsyncBaseTransport):
    def __init__(self, transport: httpx2.AsyncBaseTransport) -> None:
        self.transport = transport

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self.transport.handle_async_request(request)
        if response.has_redirect_location:
            await response.aclose()
            raise McpFailure("MCP redirects are disabled.")
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            await response.aclose()
            raise McpFailure("The MCP server returned an unsupported content encoding.")
        if isinstance(response.stream, httpx2.AsyncByteStream):
            response.stream = BoundedBody(response.stream)
        return response

    async def aclose(self) -> None:
        await self.transport.aclose()


class McpClient:
    def __init__(self, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self.transport = transport

    @asynccontextmanager
    async def connect(self, url: str, token: str | None) -> AsyncGenerator[Client, None]:
        headers = {"Accept-Encoding": "identity"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        transport = BoundedTransport(self.transport or httpx2.AsyncHTTPTransport(trust_env=False))
        async with (
            asyncio.timeout(18),
            httpx2.AsyncClient(
                transport=transport,
                headers=headers,
                trust_env=False,
                follow_redirects=False,
                cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
                timeout=httpx2.Timeout(14, connect=5),
            ) as http,
            Client(streamable_http_client(url, http_client=http)) as client,
        ):
            yield client

    async def list_tools(self, url: str, token: str | None) -> list[McpTool]:
        tools: dict[str, McpTool] = {}
        cursor = None
        try:
            async with self.connect(url, token) as client:
                for _ in range(4):
                    page = await client.list_tools(cursor=cursor)
                    for tool in page.tools:
                        if tool.annotations is not None and (
                            tool.annotations.read_only_hint is False
                            or tool.annotations.destructive_hint is True
                        ):
                            continue
                        if supported := supported_tool(
                            tool.name, tool.description or "", tool.input_schema
                        ):
                            tools[tool.name] = supported
                    cursor = page.next_cursor
                    if not cursor:
                        break
        except (ExceptionGroup, MCPError, httpx2.HTTPError, OSError, ValueError):
            raise McpFailure(
                "Could not list MCP tools. Check the endpoint and authentication."
            ) from None
        return list(tools.values())[:100]

    async def call(
        self, url: str, token: str | None, tool: McpTool, arguments: dict[str, JsonValue]
    ) -> str:
        try:
            valid = Draft202012Validator(tool.input_schema, registry=Registry()).is_valid(arguments)
        except (Unresolvable, ValueError, TypeError, RecursionError):
            valid = False
        if not valid:
            raise McpFailure("The model supplied invalid arguments for the MCP tool.")
        try:
            async with self.connect(url, token) as client:
                result = await client.session.call_tool(tool.name, arguments)
        except (ExceptionGroup, MCPError, httpx2.HTTPError, OSError, RuntimeError, ValueError):
            raise McpFailure(
                "The MCP tool did not complete. Check the server and try again."
            ) from None
        if result.is_error:
            raise McpFailure("The MCP server reported a tool error.")
        text = "\n\n".join(block.text for block in result.content if isinstance(block, TextContent))
        if not text and result.structured_content is not None:
            text = json.dumps(result.structured_content, ensure_ascii=False)
        if not text.strip():
            raise McpFailure("The MCP tool returned no text or structured data.")
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + "\n[Output shortened by Clear Sky.]"
        return text
