import asyncio
import os

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from clear_sky.accounts import PASSWORD_HASHER
from clear_sky.config import database_url
from clear_sky.mcp_client import LEARN_ENDPOINT
from clear_sky.models import (
    Account,
    AccountSession,
    CustomProviderConnection,
    DailyProviderUsage,
    LoginAttempt,
    SavedMcpServer,
)

PASSWORD = "browser-test-password-only"


async def seed() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url or url != database_url():
        raise ValueError("Set DATABASE_URL to the browser test database.")
    engine = create_async_engine(url, hide_parameters=True)
    sessions = async_sessionmaker(engine)
    try:
        async with sessions.begin() as session:
            for username, limit in (
                ("playwright-owner", None),
                ("playwright-guest", None),
                ("playwright-quota", 3),
                ("playwright-tools-quota", 1),
                ("playwright-summary-quota", 1),
            ):
                statement = insert(Account).values(
                    username=username,
                    password_hash=PASSWORD_HASHER.hash(PASSWORD),
                    daily_request_limit=limit,
                )
                account_id = await session.scalar(
                    statement.on_conflict_do_update(
                        constraint="uq_account_username",
                        set_={
                            "password_hash": statement.excluded.password_hash,
                            "disabled_at": None,
                            "daily_request_limit": limit,
                        },
                    ).returning(Account.id)
                )
                await session.execute(
                    delete(AccountSession).where(AccountSession.account_id == account_id)
                )
                await session.execute(
                    delete(DailyProviderUsage).where(DailyProviderUsage.account_id == account_id)
                )
            await session.execute(delete(LoginAttempt))
            await session.execute(
                delete(CustomProviderConnection).where(
                    CustomProviderConnection.base_url == "https://models.example.test/v1"
                )
            )
            await session.execute(
                delete(SavedMcpServer).where(SavedMcpServer.endpoint == LEARN_ENDPOINT)
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
