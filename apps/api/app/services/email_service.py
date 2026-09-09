"""Outbound account-lifecycle email — a small provider boundary, not a notification
framework.

Two capabilities only: a password-reset link and an email-verification link. Business
services (``LocalJWTAuthProvider``) depend on the :class:`EmailProvider` protocol, never
on a concrete provider, so a real one can be wired in later without touching them.

No commercial provider (SendGrid/SES/Postmark/...) has been selected for this project —
none is invented here. ``EMAIL_PROVIDER`` defaults to, and today only offers,
:class:`ConsoleEmailProvider`, which never makes a network call: it logs the fact that an
email *would* be sent — the recipient, the provider name, and which flow it was for —
so local development and every test run behave identically and never send real mail.

The finished reset/verification **link is never logged, in full or in part** — it
contains the raw, credential-bearing token as a query parameter, and a log line is not a
place that token's short lifetime or single-use guarantee can be enforced. See
``ConsoleEmailProvider``'s methods below: ``reset_url``/``verify_url`` are accepted (a
real provider needs them to compose the email body) but are deliberately never passed to
``logger.info``'s ``extra``. ``tests/unit/test_email_service.py`` asserts this directly.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.core.config import EmailProvider as EmailProviderKind
from app.core.config import Settings, settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@runtime_checkable
class EmailProvider(Protocol):
    """What the auth service needs from any email backend."""

    async def send_password_reset(self, *, to: str, reset_url: str) -> None: ...

    async def send_email_verification(self, *, to: str, verify_url: str) -> None: ...


class ConsoleEmailProvider:
    """Development/test provider. Logs that the outbound email would have been sent;
    sends nothing over the network.

    Safe to use in every test run and in local development by construction — there is no
    HTTP call, no SMTP connection, no credential to misconfigure. Also safe with respect
    to the credential-bearing links themselves: ``reset_url``/``verify_url`` are accepted
    (a real provider would need them to compose the email body) but are **never** passed
    to the logger. Only the recipient and the provider/flow name are logged — never the
    URL, in full or in part, and never the raw token it carries.
    """

    name = "console"

    async def send_password_reset(self, *, to: str, reset_url: str) -> None:
        # `reset_url` is intentionally excluded from `extra` — it carries the raw,
        # credential-bearing reset token as a query parameter. Do not add it here.
        logger.info("email_password_reset_sent", extra={"provider": self.name, "to": to})

    async def send_email_verification(self, *, to: str, verify_url: str) -> None:
        # `verify_url` is intentionally excluded from `extra` — same reasoning as above.
        logger.info("email_verification_sent", extra={"provider": self.name, "to": to})


def build_email_provider(config: Settings | None = None) -> EmailProvider:
    """Return the configured provider. Defaults to the console provider, so a fresh
    checkout, the test suite, and CI never need real email credentials."""
    cfg = config or settings
    if cfg.EMAIL_PROVIDER is EmailProviderKind.CONSOLE:
        return ConsoleEmailProvider()
    # Unreachable while EmailProvider has exactly one member — kept explicit (rather
    # than falling through silently) so adding a new provider value forces a decision
    # here rather than defaulting to console by accident.
    raise ValueError(f"No email provider is implemented for {cfg.EMAIL_PROVIDER!r}.")
