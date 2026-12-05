from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from clear_sky.models import Account, DailyProviderUsage, ProviderRequestReservation


class ProviderUsage(BaseModel):
    used: int
    limit: int
    resets_at: datetime


def utc_day() -> date:
    return datetime.now(UTC).date()


def next_midnight(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), time.min, UTC)


async def account_usage(session: AsyncSession, account: Account, default: int) -> ProviderUsage:
    day = utc_day()
    usage = await session.get(DailyProviderUsage, (account.id, day))
    limit = account.daily_request_limit
    return ProviderUsage(
        used=usage.requests if usage is not None else 0,
        limit=default if limit is None else limit,
        resets_at=next_midnight(day),
    )


class DailyLimitReached(Exception):
    def __init__(self, limit: int, day: date) -> None:
        super().__init__(
            f"This request would exceed your daily limit of {limit}. "
            "The allowance resets at midnight UTC."
        )
        self.resets_at = next_midnight(day)


class RequestQuota:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], default_limit: int) -> None:
        self.sessions = sessions
        self.default_limit = default_limit

    def limit(self, account: Account) -> int:
        override = account.daily_request_limit
        return self.default_limit if override is None else override

    async def read(self, account_id: UUID) -> ProviderUsage:
        async with self.sessions() as session:
            account = await session.get(Account, account_id)
            assert account is not None
            return await account_usage(session, account, self.default_limit)

    async def _debit(self, session: AsyncSession, account_id: UUID, day: date) -> None:
        # NO KEY UPDATE also allows concurrent foreign-key checks for new conversations.
        account = await session.scalar(
            select(Account).where(Account.id == account_id).with_for_update(key_share=True)
        )
        assert account is not None
        usage = await session.get(DailyProviderUsage, (account_id, day), with_for_update=True)
        charged = usage.requests if usage is not None else 0
        limit = self.limit(account)
        if charged >= limit:
            raise DailyLimitReached(limit, day)
        if usage is None:
            session.add(DailyProviderUsage(account_id=account_id, day=day, requests=1))
        else:
            usage.requests += 1
        await session.flush()

    async def reserve(self, session: AsyncSession, account_id: UUID, run_id: UUID) -> None:
        day = utc_day()
        await self._debit(session, account_id, day)
        session.add(ProviderRequestReservation(run_id=run_id, account_id=account_id, day=day))

    async def _refund(self, session: AsyncSession, account_id: UUID, day: date) -> None:
        await session.execute(
            update(DailyProviderUsage)
            .where(DailyProviderUsage.account_id == account_id, DailyProviderUsage.day == day)
            .values(requests=DailyProviderUsage.requests - 1)
        )

    async def dispatch(self, account_id: UUID, run_id: UUID) -> None:
        async with self.sessions.begin() as session:
            reserved_day = await session.scalar(
                delete(ProviderRequestReservation)
                .where(ProviderRequestReservation.run_id == run_id)
                .returning(ProviderRequestReservation.day)
            )
            day = utc_day()
            if reserved_day != day:
                await self._debit(session, account_id, day)
                if reserved_day is not None:
                    await self._refund(session, account_id, reserved_day)

    async def release(self, session: AsyncSession, run_id: UUID) -> None:
        reserved = (
            await session.execute(
                delete(ProviderRequestReservation)
                .where(ProviderRequestReservation.run_id == run_id)
                .returning(ProviderRequestReservation.account_id, ProviderRequestReservation.day)
            )
        ).one_or_none()
        if reserved is not None:
            await self._refund(session, reserved.account_id, reserved.day)
