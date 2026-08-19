"""Action-log writes: append-only, idempotent, with synchronous metric recomputation.

Three rules drive everything in this module.

1. **Append-only.** A log is never UPDATEd after creation. Correcting a day inserts a
   *new* row and marks the previous one superseded. The evidence trail is therefore
   complete: you can always see both what was originally claimed and what replaced it.
2. **One live log per action per local day**, enforced by a partial unique index rather
   than by application logic alone.
3. **Metrics recompute in the same transaction.** When this function returns, the log and
   the daily/weekly metric rows it affects are consistent — or nothing was written at all.
   No background worker, no eventual consistency.

`create_log` also emits the last two events of the onboarding funnel -
``onboarding.first_checkin_started`` / ``onboarding.first_checkin_completed`` - the same
`AuditService` every other funnel milestone in `app/services/onboarding_service.py` uses.
There is no separate "first check-in" endpoint (Phase 5 deliberately reuses this one
ordinary write path), so this is the one place that pair can be observed: "started" fires
once, the first time a user with zero prior logs attempts a write (regardless of whether
it succeeds), and "completed" fires alongside it only if the write actually commits -
letting a failed or abandoned first attempt read differently from a real first check-in.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.pagination import PageParams
from app.models.action import Action
from app.models.action_log import ActionLog
from app.models.enums import ActionLogStatus, AuditActor
from app.models.user import User
from app.repositories.action import ActionRepository
from app.repositories.action_log import ActionLogRepository
from app.schemas.action_log import ActionLogCreate
from app.services.audit_service import AuditService
from app.services.scoring_service import (
    ScoringService,
    completion_ratio_for,
    current_local_date,
    resolve_timezone,
)

#: How far back a client may backfill. Long enough to catch up after a trip, short enough
#: that "I forgot for three months" is a deliberate data-quality decision rather than an
#: accident.
MAX_BACKFILL_DAYS = 30


@dataclass(frozen=True, slots=True)
class ActionLogWriteResult:
    """What a write produced, including the metric it recomputed."""

    log: ActionLog
    #: Set when this write corrected an existing log for the same day.
    superseded_log_id: uuid.UUID | None
    #: ``None`` when the goal had zero eligible actions that day (no metric row exists).
    daily_score: Decimal | None
    scoring_algorithm_version: str
    #: True when this was an Idempotency-Key replay and nothing new was written.
    replayed: bool = False


class ActionLogService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ActionLogRepository(session)
        self.actions = ActionRepository(session)
        self.scoring = ScoringService(session)
        self.audit = AuditService(session)

    # ------------------------------------------------------------------ #
    # Local-date resolution
    # ------------------------------------------------------------------ #

    def resolve_local_date(
        self,
        user: User,
        requested: date | None,
        *,
        now: datetime | None = None,
    ) -> date:
        """Determine the authoritative ``local_date`` for a write.

        The value is computed **server-side** from ``user.timezone``. A client-supplied
        date is treated only as a backfill hint and is accepted only when it is the
        user's current local day or an earlier one within
        :data:`MAX_BACKFILL_DAYS` — never the future, since a client clock (or a
        malicious client) must not be able to place evidence in days that have not
        happened yet.

        Once written the value is frozen: see
        :meth:`~app.services.auth_service.LocalJWTAuthProvider.update_profile`.
        """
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
                f"in the past. The earliest date you can log is {earliest.isoformat()}."
            )
        return requested

    # ------------------------------------------------------------------ #
    # Writes
    # ------------------------------------------------------------------ #

    async def create_log(
        self,
        user: User,
        payload: ActionLogCreate,
        *,
        idempotency_key: str,
        actor: AuditActor = AuditActor.USER,
        now: datetime | None = None,
    ) -> ActionLogWriteResult:
        """Record (or correct) one action's outcome for one local day.

        If a live log already exists for that action and day, this inserts a replacement
        and supersedes the old row rather than editing it.
        """
        if not idempotency_key.strip():
            raise ValidationError("Idempotency-Key must not be blank.")

        # --- Idempotency replay -----------------------------------------
        existing = await self.repo.get_by_idempotency_key(idempotency_key, user.id)
        if existing is not None:
            return await self._replay_result(existing, user, now=now)

        # --- Ownership & validation -------------------------------------
        # `include_deleted=True` so a soft-deleted action can be distinguished from one that
        # never existed: the former gets an explanatory 422, the latter a 404.
        action = await self.actions.get_owned(payload.action_id, user.id, include_deleted=True)
        if action is None:
            # 404 rather than 403: never confirm that another user's action id exists.
            raise NotFoundError("Action not found.")
        if action.deleted_at is not None:
            raise ValidationError("This action has been deleted and can no longer be logged.")

        # --- First-check-in funnel signal --------------------------------
        # `include_superseded=True` so a corrected first log still counts as having
        # checked in at all. Recorded here - once the caller's own action is confirmed
        # to exist, but *before* the business-rule validation just below - so a
        # genuine first attempt that a user gets wrong (e.g. "partial" on a binary
        # action) still reads as an attempted-but-incomplete first check-in rather
        # than vanishing from the funnel; a request against an action id the caller
        # never owned (404, above) never counts as an attempt at all.
        is_first_checkin = await self.repo.count_for_user(user.id, include_superseded=True) == 0
        if is_first_checkin:
            self.audit.record(
                event="onboarding.first_checkin_started",
                entity_type="action",
                entity_id=action.id,
                user_id=user.id,
                actor=actor,
            )

        local_date = self.resolve_local_date(user, payload.local_date, now=now)
        self._validate_against_action(action, payload, local_date)

        ratio = completion_ratio_for(payload.status, payload.quantity, action.target_quantity)

        new_log = ActionLog(
            # Assigned explicitly rather than left to the column default, which SQLAlchemy
            # only applies at flush time: the supersede step below has to point the outgoing
            # row at this id *before* this row is inserted.
            id=uuid.uuid4(),
            user_id=user.id,
            action_id=action.id,
            goal_id=action.goal_id,
            local_date=local_date,
            logged_at=now or datetime.now(UTC),
            status=payload.status,
            quantity=payload.quantity,
            completion_ratio=ratio,
            note=(payload.note or None),
            idempotency_key=idempotency_key,
        )

        # --- Supersede any existing live log for this action/day ---------
        previous = await self.repo.get_live_for_action_date(action.id, local_date, user.id)
        superseded_id: uuid.UUID | None = None

        if previous is not None:
            # Order matters. The old row must leave the partial unique index *before* the
            # replacement enters it, so we flush the UPDATE first. The self-referential FK
            # is DEFERRABLE INITIALLY DEFERRED, which is what makes pointing at a
            # not-yet-inserted row legal until COMMIT.
            await self.repo.mark_superseded(previous, new_log.id)
            await self.session.flush()
            superseded_id = previous.id

        self.repo.add(new_log)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            # Concurrent identical write: the unique index on (user_id, idempotency_key)
            # or on the live (action_id, local_date) pair rejected this row.
            raise ConflictError(
                "A conflicting log for this action and day was just recorded. Retry the request."
            ) from exc

        # --- Recompute metrics, same transaction ------------------------
        version = await self.scoring.active_version()
        daily = await self.scoring.recompute_for_date(
            goal_id=action.goal_id,
            user_id=user.id,
            target_date=local_date,
            timezone_name=user.timezone,
            version=version,
            now=now,
        )

        self.audit.record(
            event="action_log.superseded" if superseded_id else "action_log.created",
            entity_type="action_log",
            entity_id=new_log.id,
            user_id=user.id,
            actor=actor,
            context={
                "action_id": str(action.id),
                "local_date": local_date.isoformat(),
                "status": payload.status.value,
                "completion_ratio": str(ratio),
                "superseded_log_id": str(superseded_id) if superseded_id else None,
            },
        )
        if is_first_checkin:
            # `is_first_checkin` was computed before this write - a corrected log for
            # the very first day can never be `superseded_id` here (superseding needs a
            # prior row, and by definition none existed), so this always pairs with a
            # freshly created `action_log.created` above, never a correction.
            self.audit.record(
                event="onboarding.first_checkin_completed",
                entity_type="action_log",
                entity_id=new_log.id,
                user_id=user.id,
                actor=actor,
            )

        return ActionLogWriteResult(
            log=new_log,
            superseded_log_id=superseded_id,
            daily_score=daily.score if daily is not None else None,
            scoring_algorithm_version=version,
        )

    def _validate_against_action(
        self, action: Action, payload: ActionLogCreate, local_date: date
    ) -> None:
        """Business rules that need both the action and the resolved date."""
        if local_date < action.start_date:
            raise ValidationError(
                f"This action does not start until {action.start_date.isoformat()}."
            )
        if action.end_date is not None and local_date > action.end_date:
            raise ValidationError(f"This action ended on {action.end_date.isoformat()}.")
        if payload.status is ActionLogStatus.PARTIAL and action.target_quantity is None:
            raise ValidationError(
                "A 'partial' log needs a quantified action. This action is done/not-done, "
                "so use 'completed' or 'skipped'."
            )
        if payload.quantity is not None and action.target_quantity is None:
            raise ValidationError(
                "This action has no target quantity, so a quantity cannot be recorded for it."
            )

    async def _replay_result(
        self, log: ActionLog, user: User, *, now: datetime | None
    ) -> ActionLogWriteResult:
        """Rebuild the response for an Idempotency-Key replay without writing anything.

        Standard idempotency semantics: the same key always yields the same outcome, so a
        client retrying after a dropped connection cannot double-log a day.
        """
        version = await self.scoring.active_version()
        metric = await self.scoring.daily.get_for_goal_date(
            log.goal_id, log.local_date, version, user.id
        )
        return ActionLogWriteResult(
            log=log,
            superseded_log_id=None,
            daily_score=Decimal(metric.score) if metric is not None else None,
            scoring_algorithm_version=version,
            replayed=True,
        )

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #

    async def get_log(self, log_id: uuid.UUID, user_id: uuid.UUID) -> ActionLog:
        log = await self.repo.get_owned(log_id, user_id)
        if log is None:
            raise NotFoundError("Action log not found.")
        return log

    async def list_logs(
        self,
        user_id: uuid.UUID,
        *,
        params: PageParams,
        action_id: uuid.UUID | None = None,
        goal_id: uuid.UUID | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        include_superseded: bool = False,
    ) -> tuple[list[ActionLog], int]:
        if start_date is not None and end_date is not None and end_date < start_date:
            raise ValidationError("end_date must not be before start_date.")

        total = await self.repo.count_for_user(
            user_id,
            action_id=action_id,
            goal_id=goal_id,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
        )
        logs = await self.repo.list_for_user(
            user_id,
            action_id=action_id,
            goal_id=goal_id,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
            limit=params.limit,
            offset=params.offset,
        )
        return logs, total
