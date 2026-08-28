"""Production JWT_SECRET hardening (Phase 5C-2).

Every case constructs ``Settings`` directly rather than through the process-wide
``get_settings()``/``settings`` singleton (which is cached and already built once at
import time) and passes ``_env_file=None`` so a developer's own local ``apps/api/.env``,
if one happens to exist on the machine running these tests, can never leak in and make a
case non-deterministic. Explicit keyword arguments already outrank ambient OS environment
variables in pydantic-settings' own precedence, so CI's ``JWT_SECRET=ci-only-secret-...``
job-level env var (see .github/workflows/api-ci.yml) cannot affect these either — but
``_env_file=None`` is cheap insurance against the one source that isn't in that ranking.

No real secret is ever printed, asserted-into a fixture, or logged here — every value
used is either a throwaway generated with ``secrets.token_urlsafe`` for this test only,
or one of the two known-bad placeholders the application itself already ships
(the dev fallback default and .env.example's own text).
"""

from __future__ import annotations

import secrets

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _strong_secret() -> str:
    """A fresh, valid-shape secret — generated per call, never reused across assertions."""
    return secrets.token_urlsafe(64)


class TestProductionRejectsUnsafeSecrets:
    def test_missing_jwt_secret_fails_startup(self) -> None:
        with pytest.raises(ValidationError, match="unsafe for ENVIRONMENT=production"):
            Settings(_env_file=None, ENVIRONMENT="production", JWT_SECRET="")

    def test_development_default_fails_in_production(self) -> None:
        """The insecure fallback that development relies on must never reach prod."""
        with pytest.raises(ValidationError, match="known placeholder/default value"):
            Settings(
                _env_file=None,
                ENVIRONMENT="production",
                JWT_SECRET="dev-only-insecure-secret-change-me",
            )

    def test_env_example_placeholder_fails_in_production(self) -> None:
        """Someone copying .env.example verbatim without replacing it must be caught too."""
        with pytest.raises(ValidationError, match="known placeholder/default value"):
            Settings(
                _env_file=None,
                ENVIRONMENT="production",
                JWT_SECRET="replace-me-with-a-long-random-value-at-least-32-chars",
            )

    def test_short_secret_fails_in_production(self) -> None:
        with pytest.raises(ValidationError, match="shorter than the required"):
            Settings(_env_file=None, ENVIRONMENT="production", JWT_SECRET="short-secret-value")

    def test_low_entropy_secret_fails_in_production(self) -> None:
        """32+ characters, but degenerate — a real generated secret would never look like this."""
        with pytest.raises(ValidationError, match="not contain enough distinct characters"):
            Settings(_env_file=None, ENVIRONMENT="production", JWT_SECRET="ab" * 20)

    def test_error_never_contains_the_rejected_value(self) -> None:
        weak_secret = "ab" * 20
        with pytest.raises(ValidationError) as excinfo:
            Settings(_env_file=None, ENVIRONMENT="production", JWT_SECRET=weak_secret)
        assert weak_secret not in str(excinfo.value)

    @pytest.mark.parametrize("environment", ["production", "PRODUCTION", "prod", "Prod"])
    def test_rejection_applies_regardless_of_environment_value_casing(
        self, environment: str
    ) -> None:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, ENVIRONMENT=environment, JWT_SECRET="")


class TestProductionAcceptsAStrongSecret:
    def test_generated_secret_starts_successfully(self) -> None:
        settings = Settings(_env_file=None, ENVIRONMENT="production", JWT_SECRET=_strong_secret())
        assert settings.is_production is True
        assert len(settings.JWT_SECRET) >= 32


class TestNonProductionIsUnrestricted:
    def test_local_default_still_works(self) -> None:
        """The whole point of the fallback: a fresh checkout with no real secret still runs.

        Explicitly passed rather than omitted: this test suite's own conftest.py sets an
        ambient ``JWT_SECRET`` OS environment variable for the whole session (so other
        tests never depend on this validator's behavior), which would otherwise shadow
        the field default pydantic-settings would fall back to on a real fresh checkout.
        """
        settings = Settings(
            _env_file=None, ENVIRONMENT="local", JWT_SECRET="dev-only-insecure-secret-change-me"
        )
        assert settings.is_production is False
        assert settings.JWT_SECRET == "dev-only-insecure-secret-change-me"

    def test_local_with_empty_secret_is_not_rejected(self) -> None:
        settings = Settings(_env_file=None, ENVIRONMENT="local", JWT_SECRET="")
        assert settings.JWT_SECRET == ""

    def test_staging_is_not_yet_gated_by_this_check(self) -> None:
        """Documented, deliberate scope for this phase — see docs/security.md.

        A future phase may extend this validator to staging; if that happens, this test
        should be updated deliberately rather than left silently passing for the wrong
        reason.
        """
        settings = Settings(
            _env_file=None,
            ENVIRONMENT="staging",
            JWT_SECRET="dev-only-insecure-secret-change-me",
        )
        assert settings.JWT_SECRET == "dev-only-insecure-secret-change-me"
