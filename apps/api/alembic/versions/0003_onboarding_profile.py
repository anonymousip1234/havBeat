"""Onboarding: profile, focus areas, challenges.

Adds the domain model for the First-Time User Onboarding flow. Deliberately not a JSON
blob: ``onboarding_profiles`` holds one row per user with real, independently-queryable
columns, and the two "up to 3, no duplicates" multi-select answers get their own
normalized child tables so the uniqueness rule is a database guarantee
(``UNIQUE(user_id, value)``), not just an application-level check.

``onboarding_profiles.primary_goal_id`` points at the existing ``goals`` table
(``ON DELETE SET NULL``) rather than introducing a second goal concept - onboarding
reuses ``GoalService.create_goal`` verbatim; this column only remembers *which* goal
was the onboarding one, for resumability.

As with 0001, native enum types are dropped explicitly on downgrade: autogenerate
creates them implicitly alongside the tables but never removes them, which would make
``downgrade base`` followed by ``upgrade head`` fail with "type already exists".

Revision ID: 0003_onboarding_profile
Revises: 0002_seed_metric_versions
Create Date: 2026-08-19

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_onboarding_profile"
down_revision: str | None = "0002_seed_metric_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: New native enum types this migration creates, dropped in reverse on downgrade.
ENUM_TYPES: tuple[str, ...] = (
    "challenge",
    "focus_area",
    "goal_duration_band",
    "life_stage",
    "motivation_style",
    "onboarding_stage",
    "onboarding_status",
    "reflection_time_preference",
)

#: Kept in sync with app.models.onboarding_profile - migrations are self-contained, so
#: these are literal values rather than an import from application code.
FUTURE_YOU_MAX_LENGTH = 2000
PRIDE_STATEMENT_MAX_LENGTH = 1000


def upgrade() -> None:
    op.create_table(
        "onboarding_profiles",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("not_started", "in_progress", "completed", name="onboarding_status"),
            nullable=False,
        ),
        sa.Column(
            "current_stage",
            sa.Enum(
                "about_you",
                "what_matters",
                "challenges",
                "future_you",
                "goal",
                "actions",
                "check_in_intro",
                "complete",
                name="onboarding_stage",
            ),
            nullable=False,
        ),
        sa.Column(
            "life_stage",
            sa.Enum(
                "student", "professional", "entrepreneur", "personal_growth", "other",
                name="life_stage",
            ),
            nullable=True,
        ),
        sa.Column("future_you_statement", sa.Text(), nullable=True),
        sa.Column("pride_statement", sa.Text(), nullable=True),
        sa.Column(
            "primary_goal_duration_band",
            sa.Enum("short_term", "medium_term", "long_term", name="goal_duration_band"),
            nullable=True,
        ),
        sa.Column("primary_goal_id", sa.UUID(), nullable=True),
        sa.Column(
            "reflection_time_preference",
            sa.Enum("before_sleep", "evening", "custom", name="reflection_time_preference"),
            nullable=True,
        ),
        sa.Column("reflection_time_custom", sa.String(length=64), nullable=True),
        sa.Column(
            "motivation_style",
            sa.Enum("gentle", "direct", "data_driven", "mixed", name="motivation_style"),
            nullable=True,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "future_you_statement IS NULL OR "
            f"char_length(future_you_statement) BETWEEN 1 AND {FUTURE_YOU_MAX_LENGTH}",
            name=op.f("ck_onboarding_profiles_future_you_statement_length"),
        ),
        sa.CheckConstraint(
            "pride_statement IS NULL OR "
            f"char_length(pride_statement) BETWEEN 1 AND {PRIDE_STATEMENT_MAX_LENGTH}",
            name=op.f("ck_onboarding_profiles_pride_statement_length"),
        ),
        sa.ForeignKeyConstraint(
            ["primary_goal_id"],
            ["goals.id"],
            name=op.f("fk_onboarding_profiles_primary_goal_id_goals"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_onboarding_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_onboarding_profiles")),
    )
    op.create_index(
        op.f("ix_onboarding_profiles_created_at"),
        "onboarding_profiles",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_onboarding_profiles_user_id"), "onboarding_profiles", ["user_id"], unique=True
    )

    op.create_table(
        "user_focus_areas",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "focus_area",
            sa.Enum(
                "education",
                "career_growth",
                "learning_skills",
                "finance",
                "health_fitness",
                "healthy_lifestyle",
                "mental_wellbeing",
                "discipline_time_management",
                "business",
                "relationships_family",
                "personal_growth",
                "other",
                name="focus_area",
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_focus_areas_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_focus_areas")),
        sa.UniqueConstraint("user_id", "focus_area", name="uq_user_focus_areas_user_value"),
    )
    op.create_index(
        op.f("ix_user_focus_areas_created_at"), "user_focus_areas", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_user_focus_areas_user_id"), "user_focus_areas", ["user_id"], unique=False
    )

    op.create_table(
        "user_challenges",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "challenge",
            sa.Enum(
                "consistency",
                "distraction",
                "procrastination",
                "too_many_goals",
                "no_clear_plan",
                "loses_motivation",
                "time_management",
                "no_tracking",
                "unsure",
                "maintenance",
                "other",
                name="challenge",
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_challenges_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_challenges")),
        sa.UniqueConstraint("user_id", "challenge", name="uq_user_challenges_user_value"),
    )
    op.create_index(
        op.f("ix_user_challenges_created_at"), "user_challenges", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_user_challenges_user_id"), "user_challenges", ["user_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_user_challenges_user_id"), table_name="user_challenges")
    op.drop_index(op.f("ix_user_challenges_created_at"), table_name="user_challenges")
    op.drop_table("user_challenges")

    op.drop_index(op.f("ix_user_focus_areas_user_id"), table_name="user_focus_areas")
    op.drop_index(op.f("ix_user_focus_areas_created_at"), table_name="user_focus_areas")
    op.drop_table("user_focus_areas")

    op.drop_index(op.f("ix_onboarding_profiles_user_id"), table_name="onboarding_profiles")
    op.drop_index(op.f("ix_onboarding_profiles_created_at"), table_name="onboarding_profiles")
    op.drop_table("onboarding_profiles")

    # Autogenerate creates these implicitly alongside the tables but never drops them.
    for type_name in ENUM_TYPES:
        op.execute(sa.text(f"DROP TYPE IF EXISTS {type_name}"))
