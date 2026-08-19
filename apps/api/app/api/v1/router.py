"""Aggregates every v1 router under a single prefix."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    action_logs,
    actions,
    ai,
    auth,
    goals,
    insights,
    metrics,
    onboarding,
    reflections,
    users,
)

api_router = APIRouter()

# Order matters only for documentation grouping; paths do not collide.
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(onboarding.router)
api_router.include_router(goals.router)
api_router.include_router(actions.router)
api_router.include_router(action_logs.router)
api_router.include_router(reflections.router)
# `metrics` declares its own full paths (both /goals/{id}/metrics/* and /metrics/*), so it
# carries no router-level prefix.
api_router.include_router(metrics.router)
api_router.include_router(insights.router)
api_router.include_router(ai.router)

__all__ = ["api_router"]
