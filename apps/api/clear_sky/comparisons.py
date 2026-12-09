import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from anyio import create_memory_object_stream, create_task_group
from anyio.abc import ObjectSendStream
from fastapi import HTTPException

from clear_sky.conversations import ActiveTurn, Conversations, owned_comparisons
from clear_sky.models import MAX_CONVERSATION_TITLE_LENGTH, Comparison, Conversation
from clear_sky.schemas import (
    ComparisonEvent,
    ComparisonLane,
    ComparisonRunError,
    ComparisonRunEvent,
    ComparisonStarted,
    ComparisonSummary,
    ComparisonView,
    SendComparison,
    SendMessage,
)

logger = logging.getLogger("uvicorn.error").getChild("clear_sky.comparisons")
LaneEvent = ComparisonRunEvent | ComparisonRunError


@dataclass(frozen=True)
class ComparisonTurn:
    comparison: ComparisonSummary
    left: ActiveTurn
    right: ActiveTurn


class Comparisons:
    def __init__(self, conversations: Conversations) -> None:
        self.conversations = conversations

    async def list(self, limit: int, offset: int, *, owner_id: UUID) -> list[ComparisonSummary]:
        async with self.conversations.sessions() as session:
            rows = await session.scalars(
                owned_comparisons(owner_id)
                .order_by(Comparison.updated_at.desc(), Comparison.id.desc())
                .limit(limit)
                .offset(offset)
            )
            return [ComparisonSummary.model_validate(row) for row in rows]

    async def read(self, comparison_id: UUID, *, owner_id: UUID) -> ComparisonView:
        async with self.conversations.sessions() as session:
            comparison = await session.scalar(
                owned_comparisons(owner_id).where(Comparison.id == comparison_id)
            )
            if comparison is None:
                raise HTTPException(status_code=404, detail="Comparison not found.")
        left, right = await asyncio.gather(
            self.conversations.read(comparison.left_id, owner_id=owner_id),
            self.conversations.read(comparison.right_id, owner_id=owner_id),
        )
        return ComparisonView(
            id=comparison.id,
            title=comparison.title,
            updated_at=comparison.updated_at,
            lanes=(left, right),
        )

    async def begin(
        self, body: SendComparison, *, owner_id: UUID, allow_mcp: bool = False
    ) -> ComparisonTurn:
        async with self.conversations.sessions.begin() as session:
            now = datetime.now(UTC)
            if body.comparison_id is None:
                first_line = body.content.partition("\n")[0]
                title = " ".join(first_line.split())[:MAX_CONVERSATION_TITLE_LENGTH].rstrip()
                left = Conversation(title=title, owner_id=owner_id)
                right = Conversation(title=title, owner_id=owner_id)
                session.add_all((left, right))
                await session.flush()
                comparison = Comparison(
                    title=title, left_id=left.id, right_id=right.id, updated_at=now
                )
                session.add(comparison)
                await session.flush()
            else:
                existing = await session.scalar(
                    owned_comparisons(owner_id)
                    .where(Comparison.id == body.comparison_id)
                    .with_for_update()
                )
                if existing is None:
                    raise HTTPException(status_code=404, detail="Comparison not found.")
                comparison = existing
                comparison.updated_at = now

            turn_id = uuid4()
            turns = []
            for conversation_id, agent in zip(
                (comparison.left_id, comparison.right_id), body.agents, strict=True
            ):
                turns.append(
                    await self.conversations.prepare_turn(
                        session,
                        SendMessage(
                            conversation_id=conversation_id,
                            content=body.content,
                            model=agent.model,
                            provider=agent.provider,
                            system_prompt=agent.system_prompt,
                            reasoning_effort=agent.reasoning_effort,
                            revision_artifact_id=agent.revision_artifact_id,
                            csv_attachment=body.csv_attachment,
                            mcp_server_id=agent.mcp_server_id,
                        ),
                        owner_id=owner_id,
                        allow_mcp=allow_mcp,
                        comparison_turn_id=turn_id,
                    )
                )
            summary = ComparisonSummary.model_validate(comparison)

        for turn in turns:
            self.conversations.register(turn)
        return ComparisonTurn(summary, turns[0], turns[1])

    async def cleanup(self, turn: ComparisonTurn) -> None:
        try:
            await self.conversations.cleanup(turn.left)
        finally:
            await self.conversations.cleanup(turn.right)

    async def stream(self, turn: ComparisonTurn) -> AsyncGenerator[ComparisonEvent, None]:
        yield ComparisonStarted(comparison=turn.comparison)
        send, receive = create_memory_object_stream[LaneEvent](16)

        async def forward(
            lane: ComparisonLane, active: ActiveTurn, output: ObjectSendStream[LaneEvent]
        ) -> None:
            async with output:
                try:
                    async with aclosing(self.conversations.live_stream(active)) as events:
                        async for event in events:
                            await output.send(ComparisonRunEvent(lane=lane, event=event))
                except Exception as error:  # noqa: BLE001
                    # Keep the other lane running and keep prompts out of logs.
                    logger.warning("Comparison lane %s failed (%s)", lane, type(error).__name__)
                    await output.send(ComparisonRunError(lane=lane))

        async with send, receive, create_task_group() as tasks:
            tasks.start_soon(forward, 0, turn.left, send.clone())
            tasks.start_soon(forward, 1, turn.right, send.clone())
            await send.aclose()
            try:
                async for item in receive:
                    yield item
            finally:
                tasks.cancel_scope.cancel()
