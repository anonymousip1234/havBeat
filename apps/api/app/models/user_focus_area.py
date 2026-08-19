from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.models.enums import FocusArea, pg_enum


class UserFocusArea(UUIDPrimaryKeyMixin, Base):
    """One of a user's up-to-3 selected focus areas from onboarding Stage 2.

    A normalized child table rather than an array or JSON column:
    ``UNIQUE(user_id, focus_area)`` makes "no duplicates" a database guarantee rather
    than an application-only rule, and each selection stays queryable for product
    segmentation without parsing JSON. The "at most 3" count is enforced in
    :mod:`app.services.onboarding_service`, the same place `MAX_GOALS_PER_USER` is
    enforced for goals - a per-user row count is not expressible as a column-level
    CHECK constraint.

    Rows are replaced wholesale (delete-and-reinsert) when the user edits their
    selection - see `OnboardingProfileRepository.replace_for_user` - so there is no
    `updated_at`: a row is either the user's current answer or it does not exist.
    """

    __tablename__ = "user_focus_areas"
    __table_args__ = (
        UniqueConstraint("user_id", "focus_area", name="uq_user_focus_areas_user_value"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    focus_area: Mapped[FocusArea] = mapped_column(pg_enum(FocusArea, "focus_area"), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
