"""Reflection business rules.

Reflections are narrative, not evidence: nothing is scored from them, so unlike action
logs they are ordinary mutable records. Their ``local_date`` is still computed
server-side and frozen, so a reflection stays attached to the day it was about.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.pagination import PageParams
from app.models.enums import AuditActor
from app.models.reflection import Reflection
from app.models.user import User
from app.repositories.goal import GoalRepository
from app.repositories.reflection import ReflectionRepository
from app.schemas.reflection import ReflectionCreate, ReflectionUpdate
from app.services.action_log_service import MAX_BACKFILL_DAYS
from app.services.audit_service import AuditService
from app.services.scoring_service import current_local_date, resolve_timezone


class ReflectionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ReflectionRepository(session)
        self.goals = GoalRepository(session)
        self.audit = AuditService(session)

    def resolve_local_date(
        self, user: User, requested: date | None, *, now: datetime | None = None
    ) -> date:
        """Same server-side rule as action logs: today or an earlier day, never the future."""
        tz = resolve_timezone(user.timezone)
        today_local = current_local_date(tz, now=now)
        if requested is None:
            return today_local
        if requested > today_local:
            raise ValidationError(
                f"local_date {requested.isoformat()} is in the future in your timezone "
                f"({user.timezone}, currently {today_local.isoformat()})."
            )
        earliest = today_local - timedelta(days=MAX_BACKFILL_DAYS)
        if requested < earliest:
            raise ValidationError(
                f"local_date {requested.isoformat()} is more than {MAX_BACKFILL_DAYS} days "
                f"in the past. The earliest date you can write about is {earliest.isoformat()}."
            )
        return requested

    async def create_reflection(
        self,
        user: User,
        payload: ReflectionCreate,
        *,
        actor: AuditActor = AuditActor.USER,
        now: datetime | None = None,
    ) -> Reflection:
        content = payload.content.strip()
        if not content:
            raise ValidationError("Reflection content must not be blank.")

        if payload.goal_id is not None:
            # Ownership check via the scoped repository — a foreign goal id yields 404.
            goal = await self.goals.get_owned(payload.goal_id, user.id)
            if goal is None:
                raise NotFoundError("Goal not found.")

        local_date = self.resolve_local_date(user, payload.local_date, now=now)

        reflection = Reflection(
            user_id=user.id,
            goal_id=payload.goal_id,
            local_date=local_date,
            content=content,
            mood=payload.mood,
        )
        self.repo.add(reflection)
        await self.session.flush()

        self.audit.record(
            event="reflection.created",
            entity_type="reflection",
            entity_id=reflection.id,
            user_id=user.id,
            actor=actor,
            # Deliberately not logging the body: it is personal free text.
            context={
                "local_date": local_date.isoformat(),
                "goal_id": str(payload.goal_id) if payload.goal_id else None,
                "length": len(content),
            },
        )
        return reflection

    async def get_reflection(self, reflection_id: uuid.UUID, user_id: uuid.UUID) -> Reflection:
        reflection = await self.repo.get_owned(reflection_id, user_id)
        if reflection is None:
            raise NotFoundError("Reflection not found.")
        return reflection

    async def list_reflections(
        self,
        user_id: uuid.UUID,
        *,
        params: PageParams,
        goal_id: uuid.UUID | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> tuple[list[Reflection], int]:
        if start_date is not None and end_date is not None and end_date < start_date:
            raise ValidationError("end_date must not be before start_date.")
        total = await self.repo.count_for_user(
            user_id, goal_id=goal_id, start_date=start_date, end_date=end_date
        )
        items = await self.repo.list_for_user(
            user_id,
            goal_id=goal_id,
            start_date=start_date,
            end_date=end_date,
            limit=params.limit,
            offset=params.offset,
        )
        return items, total

    async def update_reflection(
        self,
        reflection: Reflection,
        payload: ReflectionUpdate,
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> Reflection:
        """Edit content and/or mood. ``local_date`` and ``goal_id`` are immutable."""
        data = payload.model_dump(exclude_unset=True)

        if "content" in data and data["content"] is not None:
            content = str(data["content"]).strip()
            if not content:
                raise ValidationError("Reflection content must not be blank.")
            reflection.content = content
        if "mood" in data:
            reflection.mood = data["mood"]

        await self.session.flush()
        self.audit.record(
            event="reflection.updated",
            entity_type="reflection",
            entity_id=reflection.id,
            user_id=reflection.user_id,
            actor=actor,
            context={"fields": sorted(data)},
        )
        return reflection

    async def delete_reflection(
        self, reflection: Reflection, *, actor: AuditActor = AuditActor.USER
    ) -> None:
        reflection.deleted_at = datetime.now(UTC)
        await self.session.flush()
        self.audit.record(
            event="reflection.deleted",
            entity_type="reflection",
            entity_id=reflection.id,
            user_id=reflection.user_id,
            actor=actor,
        )
