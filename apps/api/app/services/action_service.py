"""Action business rules."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.pagination import PageParams
from app.models.action import Action
from app.models.enums import AuditActor
from app.models.goal import Goal
from app.repositories.action import ActionRepository
from app.repositories.goal import GoalRepository
from app.schemas.action import ActionCreate, ActionUpdate
from app.services.audit_service import AuditService

MAX_ACTIONS_PER_GOAL = 50


class ActionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ActionRepository(session)
        self.goals = GoalRepository(session)
        self.audit = AuditService(session)

    async def create_action(
        self,
        goal: Goal,
        payload: ActionCreate,
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> Action:
        """Attach a new action to a goal the caller owns.

        The caller must already have resolved ``goal`` through an ownership-scoped
        lookup, which is what the ``get_owned_goal`` dependency and the AI confirm path
        both do.
        """
        title = payload.title.strip()
        if not title:
            raise ValidationError("Action title must not be blank.")

        if payload.start_date < goal.start_date:
            raise ValidationError(
                "An action cannot start before its goal's start_date "
                f"({goal.start_date.isoformat()})."
            )

        live = await self.repo.list_for_goal(goal.id, goal.user_id)
        if len(live) >= MAX_ACTIONS_PER_GOAL:
            raise ValidationError(f"A goal may have at most {MAX_ACTIONS_PER_GOAL} actions.")

        action = Action(
            user_id=goal.user_id,
            goal_id=goal.id,
            title=title,
            description=(payload.description or None),
            cadence=payload.cadence,
            weight=payload.weight,
            target_quantity=payload.target_quantity,
            unit=(payload.unit or None),
            start_date=payload.start_date,
            end_date=payload.end_date,
        )
        self.repo.add(action)
        await self.session.flush()

        self.audit.record(
            event="action.created",
            entity_type="action",
            entity_id=action.id,
            user_id=goal.user_id,
            actor=actor,
            context={"goal_id": str(goal.id), "title": action.title},
        )
        return action

    async def get_action(self, action_id: uuid.UUID, user_id: uuid.UUID) -> Action:
        action = await self.repo.get_owned(action_id, user_id)
        if action is None:
            raise NotFoundError("Action not found.")
        return action

    async def list_actions_for_goal(
        self, goal_id: uuid.UUID, user_id: uuid.UUID, *, params: PageParams
    ) -> tuple[list[Action], int]:
        total = await self.repo.count_owned(user_id, filters=[Action.goal_id == goal_id])
        actions = await self.repo.list_for_goal(
            goal_id, user_id, limit=params.limit, offset=params.offset
        )
        return actions, total

    async def list_actions(
        self, user_id: uuid.UUID, *, params: PageParams, goal_id: uuid.UUID | None = None
    ) -> tuple[list[Action], int]:
        filters = [Action.goal_id == goal_id] if goal_id is not None else []
        total = await self.repo.count_owned(user_id, filters=filters)
        actions = await self.repo.list_for_user(
            user_id, goal_id=goal_id, limit=params.limit, offset=params.offset
        )
        return actions, total

    async def update_action(
        self,
        action: Action,
        payload: ActionUpdate,
        *,
        actor: AuditActor = AuditActor.USER,
        now: datetime | None = None,
    ) -> Action:
        """Apply a partial update.

        Notes on the fields that carry historical consequences:

        * ``start_date`` is immutable — moving it would change which past days the action
          was eligible on, silently rewriting stored scores.
        * ``weight`` changes are **not** retroactive to already-computed metric rows.
          Existing rows keep the score they were computed with; only future
          recomputations use the new weight.
        * ``is_active=false`` sets ``deactivated_at``, which ends eligibility from today
          onward rather than retroactively.
        """
        data = payload.model_dump(exclude_unset=True)
        moment = now or datetime.now(UTC)
        changed: list[str] = []

        if "title" in data and data["title"] is not None:
            title = str(data["title"]).strip()
            if not title:
                raise ValidationError("Action title must not be blank.")
            if title != action.title:
                action.title = title
                changed.append("title")

        if "description" in data:
            action.description = data["description"] or None
            changed.append("description")

        if "weight" in data and data["weight"] is not None:
            if data["weight"] <= 0:
                raise ValidationError("weight must be greater than zero.")
            action.weight = data["weight"]
            changed.append("weight")

        if "target_quantity" in data:
            action.target_quantity = data["target_quantity"]
            changed.append("target_quantity")

        if "unit" in data:
            action.unit = data["unit"] or None
            changed.append("unit")

        if "end_date" in data:
            end = data["end_date"]
            if end is not None and end < action.start_date:
                raise ValidationError("end_date must not be before the action's start_date.")
            action.end_date = end
            changed.append("end_date")

        if "is_active" in data and data["is_active"] is not None:
            if data["is_active"]:
                if action.deactivated_at is not None:
                    action.deactivated_at = None
                    changed.append("reactivated")
            elif action.deactivated_at is None:
                action.deactivated_at = moment
                changed.append("deactivated")

        if action.unit is not None and action.target_quantity is None:
            raise ValidationError("unit is only meaningful together with target_quantity.")

        await self.session.flush()

        if changed:
            self.audit.record(
                event="action.updated",
                entity_type="action",
                entity_id=action.id,
                user_id=action.user_id,
                actor=actor,
                context={"changed": sorted(changed)},
            )
        return action

    async def delete_action(
        self,
        action: Action,
        *,
        actor: AuditActor = AuditActor.USER,
        now: datetime | None = None,
    ) -> None:
        """Soft-delete an action.

        Its existing logs are left untouched — they are evidence of what happened. The
        action simply stops being eligible from today onward, so future scores no longer
        expect it while past scores stay exactly as computed.
        """
        action.deleted_at = now or datetime.now(UTC)
        await self.session.flush()
        self.audit.record(
            event="action.deleted",
            entity_type="action",
            entity_id=action.id,
            user_id=action.user_id,
            actor=actor,
            context={"goal_id": str(action.goal_id)},
        )
