from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select, update

from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    """`users` is not user-*owned* (it *is* the owner), so it uses the unscoped base."""

    model = User

    async def get_by_email(self, email: str) -> User | None:
        """Case-insensitive lookup.

        Emails are stored as provided but compared lowercased, so `A@b.com` and
        `a@b.com` cannot become two accounts.
        """
        stmt = select(User).where(func.lower(User.email) == email.strip().lower()).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def email_exists(self, email: str) -> bool:
        return await self.get_by_email(email) is not None


class RefreshTokenRepository(BaseRepository[RefreshToken]):
    model = RefreshToken

    async def get_by_hash(self, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_usable_by_hash(self, token_hash: str) -> RefreshToken | None:
        """Only tokens that are neither revoked nor expired."""
        now = datetime.now(UTC)
        stmt = (
            select(RefreshToken)
            .where(
                RefreshToken.token_hash == token_hash,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def revoke(self, token: RefreshToken, *, replaced_by_id: uuid.UUID | None = None) -> None:
        token.revoked_at = datetime.now(UTC)
        if replaced_by_id is not None:
            token.replaced_by_id = replaced_by_id

    async def revoke_all_for_user(self, user_id: uuid.UUID) -> int:
        """Revoke every live session for a user. Returns the number affected."""
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        # `execute()` is typed as returning `Result`, but a bulk UPDATE always yields a
        # `CursorResult`, which is where `rowcount` lives.
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        return int(result.rowcount or 0)

    async def purge_expired(self) -> int:
        """Housekeeping: drop rows that can no longer be used for anything."""
        stmt = delete(RefreshToken).where(RefreshToken.expires_at < datetime.now(UTC))
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        return int(result.rowcount or 0)
