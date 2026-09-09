from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select, update

from app.models.email_verification_token import EmailVerificationToken
from app.models.password_reset_token import PasswordResetToken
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


class PasswordResetTokenRepository(BaseRepository[PasswordResetToken]):
    model = PasswordResetToken

    async def get_usable_by_hash(self, token_hash: str) -> PasswordResetToken | None:
        """Only a token that is neither consumed nor expired."""
        now = datetime.now(UTC)
        stmt = (
            select(PasswordResetToken)
            .where(
                PasswordResetToken.token_hash == token_hash,
                PasswordResetToken.consumed_at.is_(None),
                PasswordResetToken.expires_at > now,
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def consume(self, token: PasswordResetToken) -> None:
        token.consumed_at = datetime.now(UTC)

    async def invalidate_all_for_user(self, user_id: uuid.UUID) -> int:
        """Consume every still-usable token for a user.

        Called when a new reset is requested (so an old, unused link stops working the
        moment a fresher one is issued — at most one live reset link per user at a time)
        and after a successful reset (so a second, unopened email from the same request
        window cannot be used after the password has already changed).
        """
        now = datetime.now(UTC)
        stmt = (
            update(PasswordResetToken)
            .where(PasswordResetToken.user_id == user_id, PasswordResetToken.consumed_at.is_(None))
            .values(consumed_at=now)
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        return int(result.rowcount or 0)


class EmailVerificationTokenRepository(BaseRepository[EmailVerificationToken]):
    model = EmailVerificationToken

    async def get_usable_by_hash(self, token_hash: str) -> EmailVerificationToken | None:
        now = datetime.now(UTC)
        stmt = (
            select(EmailVerificationToken)
            .where(
                EmailVerificationToken.token_hash == token_hash,
                EmailVerificationToken.consumed_at.is_(None),
                EmailVerificationToken.expires_at > now,
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_hash(self, token_hash: str) -> EmailVerificationToken | None:
        """Regardless of consumed/expired state — used only to tell "already used, but
        by this same link" apart from "never existed", for the idempotent-reverify case."""
        stmt = select(EmailVerificationToken).where(
            EmailVerificationToken.token_hash == token_hash
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def consume(self, token: EmailVerificationToken) -> None:
        token.consumed_at = datetime.now(UTC)

    async def invalidate_all_for_user(self, user_id: uuid.UUID) -> int:
        """Consume every still-usable token — called when issuing a fresh one (resend,
        or a second registration attempt is not possible, but a resend certainly is) so
        only the newest verification link is ever live."""
        now = datetime.now(UTC)
        stmt = (
            update(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.consumed_at.is_(None),
            )
            .values(consumed_at=now)
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        return int(result.rowcount or 0)
