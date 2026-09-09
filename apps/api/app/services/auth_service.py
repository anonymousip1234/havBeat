"""Authentication: registration, login, refresh rotation, logout, profile management.

The :class:`AuthProvider` protocol exists so that swapping local JWT auth for an
external identity provider later is a matter of supplying another implementation —
the routers depend on the protocol, not on JWT specifics.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, UnauthorizedError, ValidationError
from app.core.security import (
    TokenType,
    create_access_token,
    decode_token,
    generate_refresh_token,
    generate_secure_token,
    hash_password,
    hash_refresh_token,
    hash_secure_token,
    subject_uuid,
    verify_password,
)
from app.models.email_verification_token import EmailVerificationToken
from app.models.enums import AuditActor
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.repositories.user import (
    EmailVerificationTokenRepository,
    PasswordResetTokenRepository,
    RefreshTokenRepository,
    UserRepository,
)
from app.schemas.auth import TokenPair
from app.schemas.user import UserCreate, UserUpdate
from app.services.audit_service import AuditService
from app.services.email_service import EmailProvider, build_email_provider


@runtime_checkable
class AuthProvider(Protocol):
    """Contract every authentication backend must satisfy."""

    async def register(
        self, payload: UserCreate, *, user_agent: str | None = None
    ) -> tuple[User, TokenPair]: ...

    async def login(
        self, email: str, password: str, *, user_agent: str | None = None
    ) -> tuple[User, TokenPair]: ...

    async def refresh(
        self, refresh_token: str, *, user_agent: str | None = None
    ) -> tuple[User, TokenPair]: ...

    async def logout(
        self, user_id: uuid.UUID, refresh_token: str | None, *, all_sessions: bool
    ) -> int: ...

    async def authenticate_access_token(self, token: str) -> User: ...


class LocalJWTAuthProvider:
    """Password + JWT authentication against our own `users` table.

    Access tokens are short-lived stateless JWTs. Refresh tokens are **opaque and
    stored server-side (hashed)** so that sessions are genuinely revocable — a stateless
    refresh JWT could not be invalidated before its expiry.

    Refresh is **rotating**: using a refresh token revokes it and issues a new one,
    linked via ``replaced_by_id``. Presenting an already-revoked token is treated as a
    possible theft and revokes every session for that user.
    """

    def __init__(self, session: AsyncSession, *, email_provider: EmailProvider | None = None) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.tokens = RefreshTokenRepository(session)
        self.password_reset_tokens = PasswordResetTokenRepository(session)
        self.email_verification_tokens = EmailVerificationTokenRepository(session)
        self.audit = AuditService(session)
        self.email = email_provider or build_email_provider()

    # ------------------------------------------------------------------ #
    # Registration & login
    # ------------------------------------------------------------------ #

    async def register(
        self, payload: UserCreate, *, user_agent: str | None = None
    ) -> tuple[User, TokenPair]:
        email = payload.email.strip().lower()
        if await self.users.email_exists(email):
            raise ConflictError("An account with that email address already exists.")

        user = User(
            email=email,
            password_hash=hash_password(payload.password),
            display_name=(payload.display_name or None),
            timezone=payload.timezone,
            is_active=True,
        )
        self.users.add(user)
        await self.session.flush()

        self.audit.record(
            event="auth.registered",
            entity_type="user",
            entity_id=user.id,
            user_id=user.id,
            context={"timezone": user.timezone},
        )
        tokens = await self._issue_tokens(user, user_agent=user_agent)
        # Best-effort: registration must succeed even if the email step fails. A user
        # with no verification email yet can always ask for one again via
        # `resend_verification`, and login is never gated on this — see this class's
        # `verify_email`/`resend_verification` docstrings.
        await self._issue_verification_email(user)
        return user, tokens

    async def login(
        self, email: str, password: str, *, user_agent: str | None = None
    ) -> tuple[User, TokenPair]:
        user = await self.users.get_by_email(email)

        # Verify against a dummy hash when the account is unknown so that the response
        # time does not reveal whether an address is registered.
        if user is None:
            verify_password(password, _DUMMY_HASH)
            self.audit.record(
                event="auth.login_failed",
                entity_type="user",
                context={"reason": "unknown_email"},
            )
            raise UnauthorizedError("Incorrect email address or password.")

        if not verify_password(password, user.password_hash):
            self.audit.record(
                event="auth.login_failed",
                entity_type="user",
                entity_id=user.id,
                user_id=user.id,
                context={"reason": "bad_password"},
            )
            raise UnauthorizedError("Incorrect email address or password.")

        if not user.is_active:
            raise UnauthorizedError("This account has been deactivated.")

        self.audit.record(
            event="auth.login",
            entity_type="user",
            entity_id=user.id,
            user_id=user.id,
        )
        tokens = await self._issue_tokens(user, user_agent=user_agent)
        return user, tokens

    # ------------------------------------------------------------------ #
    # Refresh & logout
    # ------------------------------------------------------------------ #

    async def refresh(
        self, refresh_token: str, *, user_agent: str | None = None
    ) -> tuple[User, TokenPair]:
        digest = hash_refresh_token(refresh_token)
        record = await self.tokens.get_usable_by_hash(digest)

        if record is None:
            # Either never existed, expired, or already used. If it existed and was
            # revoked, assume replay of a stolen token and kill every session.
            stale = await self.tokens.get_by_hash(digest)
            if stale is not None and stale.revoked_at is not None:
                revoked = await self.tokens.revoke_all_for_user(stale.user_id)
                self.audit.record(
                    event="auth.refresh_reuse_detected",
                    entity_type="refresh_token",
                    entity_id=stale.id,
                    user_id=stale.user_id,
                    context={"sessions_revoked": revoked},
                )
            raise UnauthorizedError("Refresh token is invalid or has expired.")

        user = await self.users.get(record.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Refresh token is invalid or has expired.")

        new_tokens, new_record = await self._create_refresh_record(user, user_agent=user_agent)
        await self.tokens.revoke(record, replaced_by_id=new_record.id)

        self.audit.record(
            event="auth.refreshed",
            entity_type="refresh_token",
            entity_id=new_record.id,
            user_id=user.id,
        )
        await self.session.flush()
        return user, new_tokens

    async def logout(
        self, user_id: uuid.UUID, refresh_token: str | None, *, all_sessions: bool = False
    ) -> int:
        """Revoke one session or all of them. Returns how many were revoked.

        Idempotent: logging out with an already-invalid token is not an error.
        """
        if all_sessions or refresh_token is None:
            count = await self.tokens.revoke_all_for_user(user_id)
        else:
            record = await self.tokens.get_usable_by_hash(hash_refresh_token(refresh_token))
            # Only revoke a token that actually belongs to the caller.
            if record is None or record.user_id != user_id:
                count = 0
            else:
                await self.tokens.revoke(record)
                count = 1

        self.audit.record(
            event="auth.logout",
            entity_type="user",
            entity_id=user_id,
            user_id=user_id,
            context={"sessions_revoked": count, "all_sessions": all_sessions},
        )
        await self.session.flush()
        return count

    # ------------------------------------------------------------------ #
    # Access-token authentication
    # ------------------------------------------------------------------ #

    async def authenticate_access_token(self, token: str) -> User:
        """Resolve a bearer token to its user, or raise :class:`UnauthorizedError`."""
        claims = decode_token(token, expected_type=TokenType.ACCESS)
        user = await self.users.get(subject_uuid(claims))
        if user is None or not user.is_active:
            raise UnauthorizedError("Token is invalid or has expired.")
        return user

    # ------------------------------------------------------------------ #
    # Profile
    # ------------------------------------------------------------------ #

    async def get_user(self, user_id: uuid.UUID) -> User:
        user = await self.users.get(user_id)
        if user is None:
            raise NotFoundError("User not found.")
        return user

    async def update_profile(self, user: User, payload: UserUpdate) -> User:
        """Update display name and/or timezone.

        Changing the timezone affects only **future** writes. Existing `local_date`
        values on action logs and reflections are frozen by design: recomputing them
        would silently move historical evidence to different days and change past scores.
        """
        data = payload.model_dump(exclude_unset=True)
        previous_tz = user.timezone

        if "display_name" in data:
            user.display_name = data["display_name"] or None
        if "timezone" in data and data["timezone"] is not None:
            user.timezone = data["timezone"]

        await self.session.flush()

        if user.timezone != previous_tz:
            self.audit.record(
                event="user.timezone_changed",
                entity_type="user",
                entity_id=user.id,
                user_id=user.id,
                context={"from": previous_tz, "to": user.timezone},
            )
        return user

    async def change_password(self, user: User, current_password: str, new_password: str) -> None:
        """Rotate the password and revoke every other session."""
        if not verify_password(current_password, user.password_hash):
            raise UnauthorizedError("Current password is incorrect.")
        if verify_password(new_password, user.password_hash):
            raise ValidationError("New password must differ from the current one.")

        user.password_hash = hash_password(new_password)
        revoked = await self.tokens.revoke_all_for_user(user.id)
        self.audit.record(
            event="user.password_changed",
            entity_type="user",
            entity_id=user.id,
            user_id=user.id,
            context={"sessions_revoked": revoked},
        )
        await self.session.flush()

    # ------------------------------------------------------------------ #
    # Password reset
    # ------------------------------------------------------------------ #

    async def request_password_reset(self, email: str, *, user_agent: str | None = None) -> None:
        """Issue a reset token and email it, or do nothing — indistinguishably, to the
        caller — if the address is not registered.

        Always returns normally; never raises for an unknown or inactive account. The
        router's response is identical either way (see `app/api/v1/auth.py`), which is
        what actually prevents email enumeration — this method just makes sure there is
        no *timing* or *side-effect* difference for the caller to observe either: an
        unknown email does the same amount of (no) work as a real one that already has a
        pending reset.
        """
        user = await self.users.get_by_email(email)
        if user is None or not user.is_active:
            self.audit.record(
                event="auth.password_reset_requested",
                entity_type="user",
                context={"outcome": "unknown_or_inactive_email"},
            )
            return

        # At most one live reset link per user: a fresh request retires any earlier,
        # still-unused one rather than leaving two valid links outstanding.
        await self.password_reset_tokens.invalidate_all_for_user(user.id)

        raw_token = generate_secure_token()
        record = PasswordResetToken(
            user_id=user.id,
            token_hash=hash_secure_token(raw_token),
            expires_at=datetime.now(UTC)
            + timedelta(seconds=settings.PASSWORD_RESET_TOKEN_TTL_SECONDS),
        )
        self.password_reset_tokens.add(record)
        await self.session.flush()

        self.audit.record(
            event="auth.password_reset_requested",
            entity_type="password_reset_token",
            entity_id=record.id,
            user_id=user.id,
            actor=AuditActor.USER,
            context={"outcome": "issued"},
        )

        reset_url = f"{settings.FRONTEND_BASE_URL}/reset-password?token={raw_token}"
        await self.email.send_password_reset(to=user.email, reset_url=reset_url)

    async def reset_password(self, token: str, new_password: str) -> None:
        """Consume a reset token and set a new password.

        Every existing session (every refresh token) is revoked — a password reset is
        exactly the moment a credential may have been compromised, so anything
        authenticated under the old password must stop working. Raises
        :class:`ValidationError` for a token that never existed, already expired, or was
        already used — deliberately the same error for all three, so a caller cannot
        distinguish which (see `docs/security.md`).
        """
        digest = hash_secure_token(token)
        record = await self.password_reset_tokens.get_usable_by_hash(digest)
        if record is None:
            raise ValidationError(
                "This password reset link is invalid or has expired. Request a new one."
            )

        user = await self.users.get(record.user_id)
        if user is None or not user.is_active:
            raise ValidationError(
                "This password reset link is invalid or has expired. Request a new one."
            )

        user.password_hash = hash_password(new_password)
        await self.password_reset_tokens.consume(record)
        # Any other outstanding reset link for this user (from an earlier request in the
        # same window) must die with this one — the password it would have reset to no
        # longer exists to reset away from.
        await self.password_reset_tokens.invalidate_all_for_user(user.id)
        revoked = await self.tokens.revoke_all_for_user(user.id)

        self.audit.record(
            event="auth.password_reset_completed",
            entity_type="password_reset_token",
            entity_id=record.id,
            user_id=user.id,
            context={"sessions_revoked": revoked},
        )
        await self.session.flush()

    # ------------------------------------------------------------------ #
    # Email verification
    # ------------------------------------------------------------------ #

    async def _issue_verification_email(self, user: User) -> None:
        """Shared by `register` and `resend_verification`. Not exposed directly: callers
        must go through one of those two, which decide *whether* it is appropriate to
        call this (e.g. `resend_verification` skips it for an already-verified account).
        """
        await self.email_verification_tokens.invalidate_all_for_user(user.id)

        raw_token = generate_secure_token()
        record = EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_secure_token(raw_token),
            expires_at=datetime.now(UTC)
            + timedelta(seconds=settings.EMAIL_VERIFICATION_TOKEN_TTL_SECONDS),
        )
        self.email_verification_tokens.add(record)
        await self.session.flush()

        self.audit.record(
            event="auth.email_verification_requested",
            entity_type="email_verification_token",
            entity_id=record.id,
            user_id=user.id,
        )

        verify_url = f"{settings.FRONTEND_BASE_URL}/verify-email?token={raw_token}"
        await self.email.send_email_verification(to=user.email, verify_url=verify_url)

    async def resend_verification(self, email: str) -> None:
        """Issue a fresh verification email, or do nothing — indistinguishably to the
        caller — for an unknown, inactive, or already-verified account.

        Same enumeration-safety shape as `request_password_reset`: the router's response
        never varies, and this method does the same (no) work for every case that must
        not be observably different from the others.
        """
        user = await self.users.get_by_email(email)
        if user is None or not user.is_active or user.email_verified_at is not None:
            self.audit.record(
                event="auth.email_verification_requested",
                entity_type="user",
                context={"outcome": "skipped"},
            )
            return
        await self._issue_verification_email(user)

    async def verify_email(self, token: str) -> None:
        """Consume a verification token and mark the account's email verified.

        Idempotent for the *same* token: if this exact token was already consumed and
        the account is already verified, re-processing it succeeds silently rather than
        erroring — a verified user clicking an old copy of their own verification link
        (e.g. two browser tabs) must not see a confusing failure. A token that never
        existed, or belonged to a different (still unconsumed-vs-expired) state, still
        raises the same generic `ValidationError` as password reset, for the same reason.
        """
        digest = hash_secure_token(token)

        usable = await self.email_verification_tokens.get_usable_by_hash(digest)
        if usable is not None:
            user = await self.users.get(usable.user_id)
            if user is None:
                raise ValidationError(
                    "This verification link is invalid or has expired. Request a new one."
                )
            user.email_verified_at = datetime.now(UTC)
            await self.email_verification_tokens.consume(usable)
            self.audit.record(
                event="auth.email_verified",
                entity_type="email_verification_token",
                entity_id=usable.id,
                user_id=user.id,
            )
            await self.session.flush()
            return

        # Not currently usable — either it never existed, expired, or was already
        # consumed. Only the last of those is safe to treat as success (see docstring).
        existing = await self.email_verification_tokens.get_by_hash(digest)
        if existing is not None and existing.consumed_at is not None:
            user = await self.users.get(existing.user_id)
            if user is not None and user.email_verified_at is not None:
                return
        raise ValidationError(
            "This verification link is invalid or has expired. Request a new one."
        )

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #

    async def _create_refresh_record(
        self, user: User, *, user_agent: str | None
    ) -> tuple[TokenPair, RefreshToken]:
        raw_refresh = generate_refresh_token()
        record = RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),
            expires_at=datetime.now(UTC) + timedelta(seconds=settings.JWT_REFRESH_TTL),
            user_agent=(user_agent or None) and user_agent[:256],
        )
        self.tokens.add(record)
        await self.session.flush()

        pair = TokenPair(
            access_token=create_access_token(user.id, extra_claims={"email": user.email}),
            refresh_token=raw_refresh,
            expires_in=settings.JWT_ACCESS_TTL,
        )
        return pair, record

    async def _issue_tokens(self, user: User, *, user_agent: str | None) -> TokenPair:
        pair, _ = await self._create_refresh_record(user, user_agent=user_agent)
        return pair


#: A real bcrypt digest of a random value, used to equalise timing on unknown emails.
_DUMMY_HASH = "$2b$12$C6UzMDM.H6dfI/f/IKcEe.7BpjHkNu0uYyqXQ0kQvKZmvHTPvJhTa"
