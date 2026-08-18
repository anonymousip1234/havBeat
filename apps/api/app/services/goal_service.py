"""Goal business rules.

Every method takes ``user_id`` and passes it to the repository, so a caller holding
someone else's goal id simply gets :class:`NotFoundError`. This is the same code path the
AI read tools use.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.pagination import PageParams
from app.models.enums import AuditActor, GoalStatus
from app.models.goal import Goal
from app.repositories.action import ActionRepository
from app.repositories.goal import GoalRepository
from app.schemas.goal import GoalCreate, GoalUpdate
from app.services.audit_service import AuditService

MAX_GOALS_PER_USER = 100


class GoalService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = GoalRepository(session)
        self.actions = ActionRepository(session)
        self.audit = AuditService(session)

    async def create_goal(
        self,
        user_id: uuid.UUID,
        payload: GoalCreate,
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> Goal:
        """Create a goal.

        ``actor`` distinguishes a direct REST call from a confirmed AI proposal. Both go
        through this one function, so the validation below cannot be bypassed by the AI
        path — that is the whole point of routing tools through services.
        """
        title = payload.title.strip()
        if not title:
            raise ValidationError("Goal title must not be blank.")

        if await self.repo.title_exists(user_id, title):
            raise ConflictError(f"You already have a goal titled '{title}'.")

        existing = await self.repo.count_owned(user_id)
        if existing >= MAX_GOALS_PER_USER:
            raise ValidationError(
                f"You have reached the maximum of {MAX_GOALS_PER_USER} goals. "
                "Archive one before creating another."
            )

        goal = Goal(
            user_id=user_id,
            title=title,
            description=(payload.description or None),
            status=payload.status,
            start_date=payload.start_date,
            target_date=payload.target_date,
        )
        self.repo.add(goal)
        await self.session.flush()

        self.audit.record(
            event="goal.created",
            entity_type="goal",
            entity_id=goal.id,
            user_id=user_id,
            actor=actor,
            context={"title": goal.title, "status": goal.status.value},
        )
        return goal

    async def get_goal(self, goal_id: uuid.UUID, user_id: uuid.UUID) -> Goal:
        goal = await self.repo.get_owned(goal_id, user_id)
        if goal is None:
            raise NotFoundError("Goal not found.")
        return goal

    async def list_goals(
        self,
        user_id: uuid.UUID,
        *,
        params: PageParams,
        status: GoalStatus | None = None,
    ) -> tuple[list[Goal], int]:
        filters = self.repo.filter_status(status)
        total = await self.repo.count_owned(user_id, filters=filters)
        goals = await self.repo.list_for_user(
            user_id, status=status, limit=params.limit, offset=params.offset
        )
        return goals, total

    async def action_counts(self, goals: list[Goal], user_id: uuid.UUID) -> dict[uuid.UUID, int]:
        return await self.repo.count_actions([goal.id for goal in goals], user_id)

    async def update_goal(
        self,
        goal: Goal,
        payload: GoalUpdate,
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> Goal:
        """Apply a partial update.

        ``start_date`` is not updatable — see :class:`~app.schemas.goal.GoalUpdate`.
        """
        data = payload.model_dump(exclude_unset=True)
        changed: dict[str, object] = {}

        if "title" in data and data["title"] is not None:
            title = str(data["title"]).strip()
            if not title:
                raise ValidationError("Goal title must not be blank.")
            if title.lower() != goal.title.lower() and await self.repo.title_exists(
                goal.user_id, title, exclude_id=goal.id
            ):
                raise ConflictError(f"You already have a goal titled '{title}'.")
            if title != goal.title:
                changed["title"] = title
                goal.title = title

        if "description" in data:
            goal.description = data["description"] or None
            changed["description"] = "updated"

        if "target_date" in data:
            target = data["target_date"]
            if target is not None and target < goal.start_date:
                raise ValidationError("target_date must not be before the goal's start_date.")
            goal.target_date = target
            changed["target_date"] = str(target)

        if "status" in data and data["status"] is not None:
            new_status = GoalStatus(data["status"])
            if new_status is not goal.status:
                changed["status"] = new_status.value
                goal.status = new_status

        await self.session.flush()

        if changed:
            self.audit.record(
                event="goal.updated",
                entity_type="goal",
                entity_id=goal.id,
                user_id=goal.user_id,
                actor=actor,
                context={"changed": sorted(changed)},
            )
        return goal

    async def delete_goal(self, goal: Goal, *, actor: AuditActor = AuditActor.USER) -> None:
        """Soft-delete a goal and cascade the soft delete to its actions.

        Rows are retained because historical metrics reference them. Deletion takes effect
        from today onward and does not rewrite past scores.
        """
        now = datetime.now(UTC)
        goal.deleted_at = now

        actions = await self.actions.list_for_goal(goal.id, goal.user_id)
        for action in actions:
            action.deleted_at = now

        await self.session.flush()
        self.audit.record(
            event="goal.deleted",
            entity_type="goal",
            entity_id=goal.id,
            user_id=goal.user_id,
            actor=actor,
            context={"actions_deleted": len(actions)},
        )
