import math
import re
import secrets
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, cast
from uuid import UUID

from anyio import CapacityLimiter, to_thread
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from clear_sky.accounts import PASSWORD_HASHER, AccountError, normalize_username
from clear_sky.models import Account, AccountSession, LoginAttempt

COOKIE = "clear_sky_session"
SESSION_LIFETIME = timedelta(days=7)
LOGIN_WINDOW = timedelta(minutes=15)
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


class Login(BaseModel):
    username: Annotated[str, StringConstraints(max_length=128)]
    password: Annotated[str, StringConstraints(max_length=256)]


class SignedIn(BaseModel):
    id: UUID
    username: str
    is_owner: bool = False


def token_hash(request: Request) -> bytes | None:
    token = request.cookies.get(COOKIE, "")
    return sha256(token.encode()).digest() if TOKEN.fullmatch(token) else None


def verify_password(encoded: str, password: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


class Authentication:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        public_origin: str | None,
        owner_username: str | None = None,
    ) -> None:
        self.sessions = sessions
        self.public_origin = public_origin
        self.owner_username = owner_username
        self.hash_limit = CapacityLimiter(4)
        self.dummy_hash = PASSWORD_HASHER.hash(secrets.token_urlsafe(32))

    def check_origin(self, request: Request) -> None:
        expected = self.public_origin or f"{request.url.scheme}://{request.url.netloc}"
        if request.headers.get("origin") != expected:
            raise HTTPException(
                status_code=403, detail="The request origin does not match Clear Sky."
            )

    def secure_cookie(self, request: Request) -> bool:
        return self.public_origin is not None or request.url.scheme == "https"

    async def reserve_login(self, request: Request, username: str) -> None:
        address = request.client.host if request.client else "unknown"
        limits = ((f"address:{address}", 60), (f"username:{username}", 10))
        now = datetime.now(UTC)
        end = now + LOGIN_WINDOW
        retry_after: int | None = None
        async with self.sessions.begin() as session:
            await session.execute(delete(LoginAttempt).where(LoginAttempt.expires_at <= now))
            for identifier, limit in limits:
                statement = insert(LoginAttempt).values(
                    key=sha256(identifier.encode()).hexdigest(), attempts=1, expires_at=end
                )
                expired = LoginAttempt.expires_at <= now
                count, expires_at = (
                    await session.execute(
                        statement.on_conflict_do_update(
                            index_elements=[LoginAttempt.key],
                            set_={
                                "attempts": case(
                                    (expired, 1),
                                    else_=func.least(LoginAttempt.attempts + 1, limit + 1),
                                ),
                                "expires_at": case((expired, end), else_=LoginAttempt.expires_at),
                            },
                        ).returning(LoginAttempt.attempts, LoginAttempt.expires_at)
                    )
                ).one()
                if count > limit:
                    retry_after = max(1, math.ceil((expires_at - now).total_seconds()))
                    break
        if retry_after is not None:
            raise HTTPException(
                status_code=429,
                detail="Too many sign-in attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )

    async def login(self, body: Login, request: Request, response: Response) -> SignedIn:
        self.check_origin(request)
        try:
            username = normalize_username(body.username)
        except AccountError:
            username = ""
        await self.reserve_login(request, username)
        async with self.sessions() as session:
            account = await session.scalar(
                select(Account).where(Account.username == username, Account.disabled_at.is_(None))
            )
        encoded = account.password_hash if account is not None else self.dummy_hash
        valid = await to_thread.run_sync(
            verify_password, encoded, body.password, limiter=self.hash_limit
        )
        if not valid or account is None:
            raise HTTPException(status_code=401, detail="Incorrect username or password.")

        token = secrets.token_urlsafe(32)
        async with self.sessions.begin() as session:
            # Serialize session creation with password reset and account disable.
            current = await session.scalar(
                select(Account)
                .where(
                    Account.id == account.id,
                    Account.password_hash == encoded,
                    Account.disabled_at.is_(None),
                )
                .with_for_update()
            )
            if current is None:
                raise HTTPException(status_code=401, detail="Incorrect username or password.")
            if (previous := token_hash(request)) is not None:
                await session.execute(
                    delete(AccountSession).where(AccountSession.token_hash == previous)
                )
            session.add(
                AccountSession(
                    token_hash=sha256(token.encode()).digest(),
                    account_id=current.id,
                    expires_at=datetime.now(UTC) + SESSION_LIFETIME,
                )
            )
        response.set_cookie(
            COOKIE,
            token,
            max_age=int(SESSION_LIFETIME.total_seconds()),
            secure=self.secure_cookie(request),
            httponly=True,
            samesite="lax",
        )
        return SignedIn(
            id=account.id,
            username=account.username,
            is_owner=account.username == self.owner_username,
        )

    async def logout(self, request: Request, response: Response) -> None:
        self.check_origin(request)
        if (digest := token_hash(request)) is not None:
            async with self.sessions.begin() as session:
                await session.execute(
                    delete(AccountSession).where(AccountSession.token_hash == digest)
                )
        response.delete_cookie(
            COOKIE, secure=self.secure_cookie(request), httponly=True, samesite="lax"
        )

    async def signed_in(self, request: Request) -> SignedIn:
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            self.check_origin(request)
        digest = token_hash(request)
        if digest is not None:
            async with self.sessions() as session:
                row = (
                    await session.execute(
                        select(Account.id, Account.username)
                        .join(AccountSession, AccountSession.account_id == Account.id)
                        .where(
                            AccountSession.token_hash == digest,
                            AccountSession.expires_at > func.now(),
                            Account.disabled_at.is_(None),
                        )
                    )
                ).one_or_none()
                if row is not None:
                    return SignedIn(
                        id=row.id,
                        username=row.username,
                        is_owner=row.username == self.owner_username,
                    )
        raise HTTPException(status_code=401, detail="Sign in to Clear Sky.")


async def current_account(request: Request) -> SignedIn:
    return await cast(Authentication, request.app.state.auth).signed_in(request)


class PrivateApiCache:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return

        async def send_private(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_private)
