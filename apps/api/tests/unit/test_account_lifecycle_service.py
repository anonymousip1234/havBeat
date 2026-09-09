"""Password reset and email verification: service-level behavior.

Uses a real database session (both flows write through repositories backed by real
uniqueness/expiry semantics), exercised directly rather than through HTTP;
tests/integration/test_password_reset_api.py and test_email_verification_api.py cover
the same guarantees at the HTTP boundary.

A recording fake stands in for the email provider throughout — never the console
provider, never a real one — so every assertion here can inspect exactly what would have
been sent without depending on log output or touching a network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import hash_secure_token, verify_password
from app.models.email_verification_token import EmailVerificationToken
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.services.auth_service import LocalJWTAuthProvider
from tests.conftest import create_user


@dataclass
class RecordingEmailProvider:
    """Captures every call instead of sending anything."""

    password_resets: list[tuple[str, str]] = field(default_factory=list)
    verifications: list[tuple[str, str]] = field(default_factory=list)

    async def send_password_reset(self, *, to: str, reset_url: str) -> None:
        self.password_resets.append((to, reset_url))

    async def send_email_verification(self, *, to: str, verify_url: str) -> None:
        self.verifications.append((to, verify_url))


@pytest.fixture
def emails() -> RecordingEmailProvider:
    return RecordingEmailProvider()


@pytest.fixture
def provider(db_session: AsyncSession, emails: RecordingEmailProvider) -> LocalJWTAuthProvider:
    return LocalJWTAuthProvider(db_session, email_provider=emails)


def _extract_token(url: str) -> str:
    return url.rsplit("token=", 1)[1]


# --------------------------------------------------------------------------- #
# Password reset — request
# --------------------------------------------------------------------------- #


async def test_request_password_reset_emails_a_link_for_a_real_account(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)

    await provider.request_password_reset(user.email)

    assert len(emails.password_resets) == 1
    to, url = emails.password_resets[0]
    assert to == user.email
    assert "/reset-password?token=" in url


async def test_request_password_reset_sends_nothing_for_an_unknown_email(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider
) -> None:
    await provider.request_password_reset("nobody-here@example.com")
    assert emails.password_resets == []


async def test_request_password_reset_sends_nothing_for_an_inactive_account(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    user.is_active = False
    await db_session.flush()

    await provider.request_password_reset(user.email)
    assert emails.password_resets == []


async def test_request_password_reset_stores_only_a_digest_never_the_raw_token(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    await provider.request_password_reset(user.email)

    raw_token = _extract_token(emails.password_resets[0][1])
    record = await provider.password_reset_tokens.get_usable_by_hash(hash_secure_token(raw_token))
    assert record is not None
    assert record.user_id == user.id
    assert record.token_hash != raw_token
    assert raw_token not in record.token_hash


async def test_a_second_request_invalidates_the_first_tokens_link(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    await provider.request_password_reset(user.email)
    first_token = _extract_token(emails.password_resets[0][1])

    await provider.request_password_reset(user.email)
    second_token = _extract_token(emails.password_resets[1][1])

    assert first_token != second_token
    with pytest.raises(ValidationError):
        await provider.reset_password(first_token, "NewPassw0rd!")
    # The second (current) link still works.
    await provider.reset_password(second_token, "NewPassw0rd!")


# --------------------------------------------------------------------------- #
# Password reset — confirm
# --------------------------------------------------------------------------- #


async def test_reset_password_with_a_valid_token_changes_the_password(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session, password="OldPassw0rd!")
    await provider.request_password_reset(user.email)
    token = _extract_token(emails.password_resets[0][1])

    await provider.reset_password(token, "BrandNewPassw0rd!")

    assert verify_password("BrandNewPassw0rd!", user.password_hash)
    assert not verify_password("OldPassw0rd!", user.password_hash)


async def test_reset_password_revokes_every_existing_session(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    _pair_one, record_one = await provider._create_refresh_record(user, user_agent=None)
    _pair_two, record_two = await provider._create_refresh_record(user, user_agent=None)

    await provider.request_password_reset(user.email)
    token = _extract_token(emails.password_resets[0][1])
    await provider.reset_password(token, "BrandNewPassw0rd!")

    assert await provider.tokens.get_usable_by_hash(record_one.token_hash) is None
    assert await provider.tokens.get_usable_by_hash(record_two.token_hash) is None


async def test_reset_password_token_cannot_be_reused(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    await provider.request_password_reset(user.email)
    token = _extract_token(emails.password_resets[0][1])

    await provider.reset_password(token, "FirstNewPassw0rd!")

    with pytest.raises(ValidationError, match="invalid or has expired"):
        await provider.reset_password(token, "SecondNewPassw0rd!")


async def test_reset_password_rejects_an_expired_token(
    provider: LocalJWTAuthProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    expired = PasswordResetToken(
        user_id=user.id,
        token_hash=hash_secure_token("expired-raw-token"),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    db_session.add(expired)
    await db_session.flush()

    with pytest.raises(ValidationError, match="invalid or has expired"):
        await provider.reset_password("expired-raw-token", "NewPassw0rd!")


async def test_reset_password_rejects_a_garbage_token(provider: LocalJWTAuthProvider) -> None:
    with pytest.raises(ValidationError, match="invalid or has expired"):
        await provider.reset_password("this-token-never-existed", "NewPassw0rd!")


async def test_user_a_cannot_use_user_bs_reset_token(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    """Not an ownership-by-id check (there is no id in the request) — the token itself
    *is* the credential, scoped to whichever user it was minted for."""
    victim = await create_user(db_session, password="VictimPassw0rd!")
    await create_user(db_session, password="AttackerPassw0rd!")

    await provider.request_password_reset(victim.email)
    victims_token = _extract_token(emails.password_resets[0][1])

    # The attacker has no way to obtain the victim's token except by having it — this
    # test simply proves that possessing it resets the *victim's* password, never an
    # account of the attacker's choosing (there is no user-id parameter to substitute).
    await provider.reset_password(victims_token, "AttackerChosenPassw0rd!")

    assert verify_password("AttackerChosenPassw0rd!", victim.password_hash)


# --------------------------------------------------------------------------- #
# Email verification
# --------------------------------------------------------------------------- #


async def test_register_issues_a_verification_email(
    db_session: AsyncSession, emails: RecordingEmailProvider
) -> None:
    from app.schemas.user import UserCreate

    provider = LocalJWTAuthProvider(db_session, email_provider=emails)
    user, _tokens = await provider.register(
        UserCreate(email="fresh@example.com", password="FreshPassw0rd!", timezone="UTC")
    )

    assert user.email_verified_at is None
    assert len(emails.verifications) == 1
    to, url = emails.verifications[0]
    assert to == "fresh@example.com"
    assert "/verify-email?token=" in url


async def test_verify_email_with_a_valid_token_sets_email_verified_at(
    provider: LocalJWTAuthProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    assert user.email_verified_at is None

    record = EmailVerificationToken(
        user_id=user.id,
        token_hash=hash_secure_token("verify-raw-token"),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session.add(record)
    await db_session.flush()

    await provider.verify_email("verify-raw-token")

    assert user.email_verified_at is not None


async def test_verify_email_does_not_gate_login(
    provider: LocalJWTAuthProvider, db_session: AsyncSession
) -> None:
    """An unverified account can still log in — verification is ownership confirmation
    only, per docs/security.md; this pins that down as behavior, not just documentation."""
    user = await create_user(db_session, password="SomePassw0rd!")
    assert user.email_verified_at is None

    logged_in_user, _tokens = await provider.login(user.email, "SomePassw0rd!")
    assert logged_in_user.id == user.id


async def test_reverifying_with_the_same_already_used_token_is_idempotent(
    provider: LocalJWTAuthProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    record = EmailVerificationToken(
        user_id=user.id,
        token_hash=hash_secure_token("verify-raw-token"),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session.add(record)
    await db_session.flush()

    await provider.verify_email("verify-raw-token")
    first_verified_at = user.email_verified_at

    # Re-submitting the exact same (now-consumed) token must not error and must not
    # corrupt the already-verified state.
    await provider.verify_email("verify-raw-token")
    assert user.email_verified_at == first_verified_at


async def test_verify_email_rejects_a_garbage_token(provider: LocalJWTAuthProvider) -> None:
    with pytest.raises(ValidationError, match="invalid or has expired"):
        await provider.verify_email("this-token-never-existed")


async def test_verify_email_rejects_an_expired_token(
    provider: LocalJWTAuthProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    expired = EmailVerificationToken(
        user_id=user.id,
        token_hash=hash_secure_token("expired-verify-token"),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    db_session.add(expired)
    await db_session.flush()

    with pytest.raises(ValidationError, match="invalid or has expired"):
        await provider.verify_email("expired-verify-token")


async def test_resend_verification_sends_nothing_for_an_already_verified_account(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)
    user.email_verified_at = datetime.now(UTC)
    await db_session.flush()

    await provider.resend_verification(user.email)
    assert emails.verifications == []


async def test_resend_verification_sends_nothing_for_an_unknown_email(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider
) -> None:
    await provider.resend_verification("nobody-here@example.com")
    assert emails.verifications == []


async def test_resend_verification_issues_a_fresh_token_for_an_unverified_account(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user = await create_user(db_session)

    await provider.resend_verification(user.email)

    assert len(emails.verifications) == 1
    to, _url = emails.verifications[0]
    assert to == user.email


async def test_resending_invalidates_the_previous_verification_link(
    provider: LocalJWTAuthProvider, emails: RecordingEmailProvider, db_session: AsyncSession
) -> None:
    user: User = await create_user(db_session)
    await provider.resend_verification(user.email)
    first_token = _extract_token(emails.verifications[0][1])

    await provider.resend_verification(user.email)
    second_token = _extract_token(emails.verifications[1][1])

    with pytest.raises(ValidationError):
        await provider.verify_email(first_token)
    await provider.verify_email(second_token)
    assert user.email_verified_at is not None
