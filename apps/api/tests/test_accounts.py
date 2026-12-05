import asyncio
import os
import unittest
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from clear_sky.accounts import (
    PASSWORD_HASHER,
    AccountError,
    administer,
    main,
    normalize_username,
    prompt_password_hash,
)
from clear_sky.conversations import ActiveTurn, Conversations
from clear_sky.generation import DeterministicProvider, ProviderId
from clear_sky.models import Account, AccountSession, Base, Comparison, Conversation
from clear_sky.request_quota import DailyLimitReached, RequestQuota
from clear_sky.schemas import SendMessage

DATABASE_URL = os.environ.get("TEST_EVAL_DATABASE_URL")
PASSWORD = "test password for the owner"
NEXT_PASSWORD = "test password for the reset"


class AccountCliTests(unittest.TestCase):
    def test_accepts_and_hashes_a_six_character_alphanumeric_password(self) -> None:
        password = "abc123"
        with (
            patch("clear_sky.accounts.getpass", side_effect=[password, password]) as prompt,
            patch(
                "clear_sky.accounts.run", new=AsyncMock(return_value="Created account owner.")
            ) as run,
            patch("builtins.print"),
        ):
            self.assertEqual(main(["create", "Owner"]), 0)
        self.assertEqual(prompt.call_count, 2)
        run.assert_awaited_once()
        call = run.await_args
        assert call is not None
        command, username, password_hash = call.args
        self.assertEqual((command, username), ("create", "owner"))
        self.assertTrue(password_hash.startswith("$argon2id$"))
        self.assertTrue(PASSWORD_HASHER.verify(password_hash, password))

    def test_rejects_invalid_credentials(self) -> None:
        with self.assertRaises(AccountError):
            normalize_username("owner@example.com")
        for entries in (("short", "short"), (PASSWORD, NEXT_PASSWORD)):
            with (
                self.subTest(entries=entries),
                patch("clear_sky.accounts.getpass", side_effect=entries),
                self.assertRaises(AccountError),
            ):
                prompt_password_hash()


@unittest.skipUnless(DATABASE_URL, "Set TEST_EVAL_DATABASE_URL for account database tests.")
class AccountDatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def new_schema(self, engine: AsyncEngine, schema: str) -> None:
        async with engine.begin() as connection:
            await connection.execute(CreateSchema(schema))
            await connection.run_sync(Base.metadata.create_all)

    async def drop_schema(self, engine: AsyncEngine, schema: str) -> None:
        async with engine.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True))

    async def test_account_commands_preserve_history_and_revoke_sessions(self) -> None:
        assert DATABASE_URL is not None
        schema = f"test_accounts_{uuid4().hex}"
        engine = create_async_engine(
            DATABASE_URL, execution_options={"schema_translate_map": {None: schema}}
        )
        self.addAsyncCleanup(engine.dispose)
        await self.new_schema(engine, schema)
        self.addAsyncCleanup(self.drop_schema, engine, schema)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        password_hash = PASSWORD_HASHER.hash(PASSWORD)

        async with sessions.begin() as session:
            await administer(session, "create", "owner", password_hash)
            await administer(session, "create", "guest", password_hash)
            with self.assertRaisesRegex(AccountError, "already exists"):
                await administer(session, "create", "owner", password_hash)
            accounts = {row.username: row for row in await session.scalars(select(Account))}
            owner_id, guest_id = accounts["owner"].id, accounts["guest"].id
            chat = Conversation(title="Existing chat")
            left, right = Conversation(title="Agent A"), Conversation(title="Agent B")
            guest_chat = Conversation(title="Guest chat", owner_id=guest_id)
            session.add_all((chat, left, right, guest_chat))
            await session.flush()
            session.add(
                Comparison(
                    title="Existing comparison",
                    left_id=left.id,
                    right_id=right.id,
                    updated_at=datetime.now(UTC),
                )
            )

        async with sessions.begin() as session:
            self.assertIn(
                "Assigned 3 conversations",
                await administer(session, "claim-history", "owner", None),
            )
            self.assertIn(
                "Assigned 0 conversations",
                await administer(session, "claim-history", "owner", None),
            )
            ownership = dict(
                (await session.execute(select(Conversation.id, Conversation.owner_id))).all()
            )
            self.assertEqual(
                ownership,
                {
                    chat.id: owner_id,
                    left.id: owner_id,
                    right.id: owner_id,
                    guest_chat.id: guest_id,
                },
            )
            expires_at = datetime.now(UTC) + timedelta(hours=1)
            session.add_all(
                (
                    AccountSession(
                        token_hash=b"a" * 32, account_id=owner_id, expires_at=expires_at
                    ),
                    AccountSession(
                        token_hash=b"b" * 32, account_id=guest_id, expires_at=expires_at
                    ),
                )
            )

        async with sessions.begin() as session:
            new_hash = PASSWORD_HASHER.hash(NEXT_PASSWORD)
            await administer(session, "reset-password", "owner", new_hash)
            account = await session.get(Account, owner_id)
            assert account is not None
            self.assertTrue(PASSWORD_HASHER.verify(account.password_hash, NEXT_PASSWORD))
            with self.assertRaises(VerifyMismatchError):
                PASSWORD_HASHER.verify(account.password_hash, PASSWORD)
            self.assertEqual(
                list(await session.scalars(select(AccountSession.account_id))), [guest_id]
            )

        async with sessions.begin() as session:
            await administer(session, "disable", "guest", None)
            guest = await session.get(Account, guest_id)
            assert guest is not None
            self.assertIsNotNone(guest.disabled_at)
            self.assertEqual(list(await session.scalars(select(AccountSession))), [])
            with self.assertRaisesRegex(AccountError, "active account"):
                await administer(session, "claim-history", "guest", None)

    async def test_concurrent_quota_reservations_refund_and_roll_over_at_utc_midnight(self) -> None:
        class ExternalProvider(DeterministicProvider):
            id: ProviderId = "openrouter"

        assert DATABASE_URL is not None
        schema = f"test_quota_{uuid4().hex}"
        engine = create_async_engine(
            DATABASE_URL, execution_options={"schema_translate_map": {None: schema}}
        )
        self.addAsyncCleanup(engine.dispose)
        await self.new_schema(engine, schema)
        self.addAsyncCleanup(self.drop_schema, engine, schema)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        quota = RequestQuota(sessions, 100)
        conversations = Conversations(sessions, ExternalProvider(), quota=quota)
        async with sessions.begin() as session:
            account = Account(username="quota-test", password_hash=PASSWORD_HASHER.hash(PASSWORD))
            session.add(account)
            await session.flush()
            await administer(session, "limit", account.username, None, limit_value=1)

        day = date(2026, 12, 5)
        with patch("clear_sky.request_quota.utc_day", return_value=day):
            attempts = await asyncio.gather(
                conversations.begin(SendMessage(content="One"), owner_id=account.id),
                conversations.begin(SendMessage(content="Two"), owner_id=account.id),
                return_exceptions=True,
            )
            for item in attempts:
                if isinstance(item, BaseException) and not isinstance(item, DailyLimitReached):
                    raise item
            self.assertEqual(sum(isinstance(item, DailyLimitReached) for item in attempts), 1)
            (reserved,) = [item for item in attempts if isinstance(item, ActiveTurn)]
            self.assertEqual((await quota.read(account.id)).used, 1)
            await conversations.cleanup(reserved)
            self.assertEqual((await quota.read(account.id)).used, 0)
            crossing = await conversations.begin(
                SendMessage(content="Midnight"), owner_id=account.id
            )

        with patch("clear_sky.request_quota.utc_day", return_value=day + timedelta(days=1)):
            dispatch = crossing.request.before_provider_request
            assert dispatch is not None
            await dispatch()
            await conversations.cleanup(crossing)
            self.assertEqual((await quota.read(account.id)).used, 1)

        with patch("clear_sky.request_quota.utc_day", return_value=day):
            self.assertEqual((await quota.read(account.id)).used, 0)
        async with sessions.begin() as session:
            await administer(session, "limit", account.username, None, limit_value="default")
        self.assertEqual((await quota.read(account.id)).limit, 100)
