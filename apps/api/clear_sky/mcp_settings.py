import os
import re
from typing import Annotated
from uuid import UUID, uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from clear_sky.mcp_client import (
    LEARN_ENDPOINT,
    MAX_SELECTED_TOOLS,
    BoundMcpTool,
    McpClient,
    McpFailure,
    McpTool,
    endpoint,
)
from clear_sky.models import SavedMcpServer

EndpointUrl = Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)]
ToolName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,128}$")]


class McpConnectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoint: EndpointUrl
    bearer_token: SecretStr | None = None


class TestMcpConnection(McpConnectionInput):
    server_id: UUID | None = None


class SaveMcpServer(McpConnectionInput):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    tools: Annotated[list[ToolName], Field(min_length=1, max_length=MAX_SELECTED_TOOLS)]


class McpServerView(BaseModel):
    id: UUID
    name: str
    endpoint: str
    requires_token: bool
    tools: list[McpTool]


def view(server: SavedMcpServer) -> McpServerView:
    return McpServerView(
        id=server.id,
        name=server.name,
        endpoint=server.endpoint,
        requires_token=server.encrypted_token is not None,
        tools=[McpTool.model_validate(tool) for tool in server.tools],
    )


class McpSettings:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], client: McpClient, cipher: Fernet | None
    ) -> None:
        self.sessions = sessions
        self.client = client
        self.cipher = cipher
        self.allowed = {LEARN_ENDPOINT}
        for entry in os.environ.get("CLEAR_SKY_MCP_ENDPOINTS", "").split(","):
            url = entry.strip()
            if url:
                self.allowed.add(endpoint(url, {url}))

    def checked_url(self, url: str) -> str:
        try:
            return endpoint(url, self.allowed)
        except ValueError:
            raise HTTPException(
                422, "Use an HTTPS endpoint listed in CLEAR_SKY_MCP_ENDPOINTS."
            ) from None

    @staticmethod
    async def owned_server(
        session: AsyncSession, server_id: UUID, owner_id: UUID
    ) -> SavedMcpServer:
        server = await session.scalar(
            select(SavedMcpServer).where(
                SavedMcpServer.id == server_id, SavedMcpServer.owner_id == owner_id
            )
        )
        if server is None:
            raise HTTPException(404, "MCP server not found.")
        return server

    def token(self, server: SavedMcpServer) -> str | None:
        if server.encrypted_token is None:
            return None
        if self.cipher is not None:
            try:
                return self.cipher.decrypt(server.encrypted_token).decode()
            except InvalidToken:
                pass
        raise HTTPException(503, "Could not read the saved MCP token. Check the encryption key.")

    def supplied_token(
        self, body: McpConnectionInput, url: str, previous: SavedMcpServer | None
    ) -> str | None:
        if body.bearer_token is not None:
            token = body.bearer_token.get_secret_value().strip()
            if token and re.fullmatch(r"[!-~]{1,2048}", token) is None:
                raise HTTPException(422, "Enter a valid bearer token.")
            return token or None
        if previous is not None and previous.endpoint == url:
            return self.token(previous)
        return None

    async def servers(self, owner_id: UUID) -> list[McpServerView]:
        async with self.sessions() as session:
            records = await session.scalars(
                select(SavedMcpServer)
                .where(SavedMcpServer.owner_id == owner_id)
                .order_by(SavedMcpServer.name, SavedMcpServer.id)
            )
            return [view(server) for server in records]

    async def test(self, body: TestMcpConnection, owner_id: UUID) -> list[McpTool]:
        url = self.checked_url(body.endpoint)
        async with self.sessions() as session:
            previous = (
                await self.owned_server(session, body.server_id, owner_id)
                if body.server_id
                else None
            )
            token = self.supplied_token(body, url, previous)
        try:
            return await self.client.list_tools(url, token)
        except McpFailure as error:
            raise HTTPException(422, str(error)) from None

    async def save(
        self, body: SaveMcpServer, owner_id: UUID, server_id: UUID | None = None
    ) -> McpServerView:
        url = self.checked_url(body.endpoint)
        async with self.sessions() as session:
            previous = await self.owned_server(session, server_id, owner_id) if server_id else None
            prior_token = previous.encrypted_token if previous else None
            prior_url = previous.endpoint if previous else None
            token = self.supplied_token(body, url, previous)
        encrypted = None
        if token:
            if self.cipher is None:
                raise HTTPException(
                    503, "Set CLEAR_SKY_PROVIDER_ENCRYPTION_KEY to save bearer tokens."
                )
            encrypted = self.cipher.encrypt(token.encode())
        try:
            discovered = {tool.name: tool for tool in await self.client.list_tools(url, token)}
        except McpFailure as error:
            raise HTTPException(422, str(error)) from None
        if not set(body.tools).issubset(discovered):
            raise HTTPException(422, "Select tools listed by this MCP server.")
        tools = [discovered[name].model_dump(mode="json") for name in dict.fromkeys(body.tools)]
        async with self.sessions.begin() as session:
            if server_id:
                server = await self.owned_server(session, server_id, owner_id)
                await session.refresh(server, with_for_update=True)
                if server.encrypted_token != prior_token or server.endpoint != prior_url:
                    raise HTTPException(
                        409, "The connection changed. Reopen its settings and try again."
                    )
            else:
                server = SavedMcpServer(id=uuid4(), owner_id=owner_id)
                session.add(server)
            server.name, server.endpoint, server.encrypted_token, server.tools = (
                body.name,
                url,
                encrypted,
                tools,
            )
        return view(server)

    async def binding(
        self, session: AsyncSession, server_id: UUID, owner_id: UUID
    ) -> tuple[tuple[BoundMcpTool, ...], str, str | None]:
        server = await self.owned_server(session, server_id, owner_id)
        url = self.checked_url(server.endpoint)
        bindings = tuple(
            BoundMcpTool(
                server=server.name,
                alias=f"mcp_{index}_{tool.name.replace('.', '_')}"[:64],
                tool=tool,
            )
            for index, tool in enumerate(view(server).tools, 1)
        )
        return bindings, url, self.token(server)
