"""ConsoleEmailProvider: what it logs, and — the point of this file — what it never does.

No database needed: this exercises the provider directly, independent of
`LocalJWTAuthProvider` or any repository.
"""

from __future__ import annotations

import logging

import pytest

from app.services.email_service import ConsoleEmailProvider, build_email_provider

RAW_TOKEN = "SUPER-SECRET-RAW-TOKEN-DO-NOT-LOG-ME"
RESET_URL = f"https://app.example.com/reset-password?token={RAW_TOKEN}"
VERIFY_URL = f"https://app.example.com/verify-email?token={RAW_TOKEN}"


def _all_record_text(records: list[logging.LogRecord]) -> str:
    """Every string a log record could plausibly surface: the formatted message and
    every value attached via `extra=`, concatenated for one substring search."""
    parts: list[str] = []
    for record in records:
        parts.append(record.getMessage())
        parts.extend(str(value) for value in vars(record).values())
    return "\n".join(parts)


@pytest.fixture
def provider() -> ConsoleEmailProvider:
    return ConsoleEmailProvider()


async def test_send_password_reset_never_logs_the_raw_token(
    provider: ConsoleEmailProvider, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="app.services.email_service"):
        await provider.send_password_reset(to="user@example.com", reset_url=RESET_URL)

    text = _all_record_text(caplog.records)
    assert RAW_TOKEN not in text
    assert RESET_URL not in text
    # Positive control: the test would pass vacuously if nothing were logged at all.
    assert "user@example.com" in text


async def test_send_email_verification_never_logs_the_raw_token(
    provider: ConsoleEmailProvider, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="app.services.email_service"):
        await provider.send_email_verification(to="user@example.com", verify_url=VERIFY_URL)

    text = _all_record_text(caplog.records)
    assert RAW_TOKEN not in text
    assert VERIFY_URL not in text
    assert "user@example.com" in text


async def test_send_password_reset_logs_only_recipient_and_provider(
    provider: ConsoleEmailProvider, caplog: pytest.LogCaptureFixture
) -> None:
    """Pins down the exact, minimal shape — not just "no token" but "nothing more than
    what the docstring promises" — so a future change that adds a new field is a
    deliberate, reviewed decision rather than something that slips in unnoticed."""
    with caplog.at_level(logging.DEBUG, logger="app.services.email_service"):
        await provider.send_password_reset(to="user@example.com", reset_url=RESET_URL)

    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.provider == "console"  # type: ignore[attr-defined]
    assert record.to == "user@example.com"  # type: ignore[attr-defined]
    assert not hasattr(record, "reset_url")
    assert not hasattr(record, "verify_url")
    assert not hasattr(record, "url")


def test_build_email_provider_defaults_to_console() -> None:
    """No test or default-config run ever needs real email credentials."""
    assert isinstance(build_email_provider(), ConsoleEmailProvider)
