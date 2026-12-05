import argparse
import asyncio
import re
import sys
import warnings
from collections.abc import Sequence
from datetime import UTC, datetime
from getpass import GetPassWarning, getpass
from typing import Literal, cast

from argon2 import PasswordHasher
from argon2.profiles import RFC_9106_LOW_MEMORY
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from clear_sky.config import daily_request_limit, database_url, request_limit
from clear_sky.models import Account, AccountSession, Conversation
from clear_sky.request_quota import account_usage

AccountCommand = Literal["create", "reset-password", "disable", "claim-history", "limit"]
LimitValue = int | Literal["default"] | None
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,63}", re.IGNORECASE | re.ASCII)
PASSWORD_HASHER = PasswordHasher.from_parameters(RFC_9106_LOW_MEMORY)


class AccountError(ValueError):
    pass


def normalize_username(value: str) -> str:
    name = value.strip()
    if USERNAME.fullmatch(name) is None:
        raise AccountError(
            "Use 3 to 64 letters, digits, dots, underscores, or hyphens. Start with a letter or digit."
        )
    return name.lower()


def prompt_password_hash() -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        password = getpass("Password: ")
        confirmation = getpass("Confirm password: ")
    if password != confirmation:
        raise AccountError("The passwords do not match.")
    if not 6 <= len(password) <= 256:
        raise AccountError("Use a password with 6 to 256 characters.")
    return PASSWORD_HASHER.hash(password)


async def administer(
    session: AsyncSession,
    command: AccountCommand,
    username: str,
    password_hash: str | None,
    *,
    limit_value: LimitValue = None,
) -> str:
    if command == "create":
        assert password_hash is not None
        created = await session.scalar(
            insert(Account)
            .values(username=username, password_hash=password_hash)
            .on_conflict_do_nothing(constraint="uq_account_username")
            .returning(Account.id)
        )
        if created is None:
            raise AccountError("That username already exists.")
        return f"Created account {username}."

    account = await session.scalar(
        select(Account).where(Account.username == username).with_for_update()
    )
    if account is None:
        raise AccountError("Account not found.")
    if command == "limit":
        if limit_value is not None:
            account.daily_request_limit = None if limit_value == "default" else limit_value
        usage = await account_usage(session, account, daily_request_limit())
        source = "default" if account.daily_request_limit is None else "account override"
        return f"{username}: {usage.used} of {usage.limit} provider requests used today UTC ({source})."
    if command == "claim-history":
        if account.disabled_at is not None:
            raise AccountError("Choose an active account to claim history.")
        claimed = (
            update(Conversation)
            .where(Conversation.owner_id.is_(None))
            .values(owner_id=account.id)
            .returning(Conversation.id)
            .cte()
        )
        count = await session.scalar(select(func.count()).select_from(claimed))
        return f"Assigned {count} conversations to {username}, including any comparison lanes."

    if command == "reset-password":
        assert password_hash is not None
        account.password_hash = password_hash
        message = f"Reset the password for {username}."
    else:
        if account.disabled_at is None:
            account.disabled_at = datetime.now(UTC)
        message = f"Disabled account {username}."
    await session.execute(delete(AccountSession).where(AccountSession.account_id == account.id))
    return message


async def run(
    command: AccountCommand,
    username: str,
    password_hash: str | None,
    *,
    limit_value: LimitValue = None,
) -> str:
    engine = create_async_engine(database_url(), hide_parameters=True)
    try:
        sessions = async_sessionmaker(engine)
        async with sessions.begin() as session:
            return await administer(
                session, command, username, password_hash, limit_value=limit_value
            )
    finally:
        await engine.dispose()


def parse_limit(value: str) -> LimitValue:
    if value == "default":
        return "default"
    try:
        return request_limit(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage Clear Sky accounts in the local database.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("create", "Create an account"),
        ("reset-password", "Set a new password and revoke all sessions for the account"),
        ("disable", "Disable an account and revoke all of its sessions"),
        ("claim-history", "Assign unowned conversations and comparison lanes to an account"),
        ("limit", "Show, set, or reset an account's daily provider request limit"),
    ):
        command_parser = commands.add_parser(command, help=help_text)
        command_parser.add_argument("username", help="Account username")
        if command == "limit":
            command_parser.add_argument(
                "value", nargs="?", type=parse_limit, help="Daily count or 'default'"
            )
    args = parser.parse_args(argv)
    command = cast(AccountCommand, args.command)
    try:
        username = normalize_username(args.username)
        password_hash = prompt_password_hash() if command in ("create", "reset-password") else None
        limit_value = args.value if command == "limit" else None
        print(asyncio.run(run(command, username, password_hash, limit_value=limit_value)))
    except AccountError as error:
        print(error, file=sys.stderr)
        return 1
    except (EOFError, GetPassWarning):
        print("Use an interactive terminal to enter a password.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
