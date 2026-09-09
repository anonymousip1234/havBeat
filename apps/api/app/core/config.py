"""Application settings, loaded from the environment (and `.env` for local dev)."""

from __future__ import annotations

import json
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Final

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

API_DIR = Path(__file__).resolve().parents[2]

# --------------------------------------------------------------------------- #
# JWT secret strength, enforced only when ENVIRONMENT is production — see
# Settings._validate_jwt_secret_for_production below and docs/security.md's
# "Secrets" section for the full rationale. Kept deliberately coarse: this is a
# minimum-entropy floor for an HMAC signing key, not a composition policy (no
# "must contain a digit/symbol/uppercase" rule) — the kind of rigid password
# policy that tends to reject legitimate high-entropy values in some future key
# format without actually stopping a weak one chosen to satisfy it.
# --------------------------------------------------------------------------- #

#: Exact values known to be non-secret: this codebase's own dev fallback
#: (below) and .env.example's own placeholder text. A real generated secret
#: (e.g. `secrets.token_urlsafe(64)`) will never coincidentally equal either.
_INSECURE_JWT_SECRETS: Final[frozenset[str]] = frozenset(
    {
        "dev-only-insecure-secret-change-me",
        "replace-me-with-a-long-random-value-at-least-32-chars",
    }
)

#: Matches the "at least 32 chars" guidance already given in .env.example's own
#: generation command — not a new number invented for this check.
MIN_JWT_SECRET_LENGTH: Final[int] = 32

#: A coarse degeneracy filter (e.g. rejects "aaaa...a" or "abab...ab" repeated
#: to length), not a real entropy estimate. A `token_urlsafe`-style secret of
#: MIN_JWT_SECRET_LENGTH or more draws from a 64+ symbol alphabet and will
#: clear this by a wide margin; this only exists to catch a value someone
#: typed by hand to satisfy the length check above without it actually being
#: random.
MIN_JWT_SECRET_UNIQUE_CHARS: Final[int] = 8


def _jwt_secret_weakness(value: str) -> str | None:
    """Return why ``value`` is unsafe for production, or ``None`` if it's fine.

    Never includes ``value`` itself in the returned reason — callers use this
    to build an error message, and that message must never expose the secret.
    """
    if not value:
        return "it is empty"
    if value in _INSECURE_JWT_SECRETS:
        return "it matches a known placeholder/default value"
    if len(value) < MIN_JWT_SECRET_LENGTH:
        return f"it is shorter than the required {MIN_JWT_SECRET_LENGTH} characters"
    if len(set(value)) < MIN_JWT_SECRET_UNIQUE_CHARS:
        return "it does not contain enough distinct characters"
    return None


class AIProvider(StrEnum):
    MOCK = "mock"
    AZURE_OPENAI = "azure_openai"


class EmailProvider(StrEnum):
    """Mirrors AIProvider's mock-by-default posture: no test or dev run ever sends a
    real email, and a real provider is opt-in, explicit configuration — never assumed.

    Only ``console`` exists today. No commercial provider (SendGrid/SES/Postmark/...)
    has been selected for this project, and none is invented here; wiring a real one is
    later, deployment-phase work behind this same enum.
    """

    CONSOLE = "console"


class LogFormat(StrEnum):
    JSON = "json"
    CONSOLE = "console"


class Settings(BaseSettings):
    """Typed application configuration.

    Every value has a safe local default except ``JWT_SECRET``, which must be
    supplied. ``AI_PROVIDER`` deliberately defaults to ``mock`` so that neither the
    application nor its tests ever require real Azure OpenAI credentials.
    """

    model_config = SettingsConfigDict(
        env_file=(API_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- General ----------------------------------------------------------
    ENVIRONMENT: str = "local"
    DEBUG: bool = False
    PROJECT_NAME: str = "havBeat API"
    API_V1_PREFIX: str = "/api/v1"

    # --- Database ---------------------------------------------------------
    DATABASE_URL: str = "postgresql+asyncpg://havbeat:havbeat@127.0.0.1:5432/havbeat"
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_ECHO: bool = False

    # --- Auth -------------------------------------------------------------
    JWT_SECRET: str = "dev-only-insecure-secret-change-me"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TTL: int = 900  # 15 minutes
    JWT_REFRESH_TTL: int = 2_592_000  # 30 days
    BCRYPT_ROUNDS: int = 12

    # --- Account lifecycle (password reset / email verification) ----------
    # Short: a reset link is a standing bearer credential for "become this user" until
    # used or expired, so its exposure window should be no longer than it takes a real
    # user to receive and open the email.
    PASSWORD_RESET_TOKEN_TTL_SECONDS: int = 1_800  # 30 minutes
    # Longer than the reset window: verification only confirms mailbox ownership, not
    # account access, so the lower stakes justify not forcing a same-session click.
    # Matches this codebase's existing AI_PROPOSAL_TTL_SECONDS precedent (24h).
    EMAIL_VERIFICATION_TOKEN_TTL_SECONDS: int = 86_400  # 24 hours
    # Where the web app lives, for building the links these two flows email out. Mirrors
    # apps/web's own NEXT_PUBLIC_APP_URL default — the two are independent settings (one
    # per app, per CLAUDE.md's server/client boundary) but describe the same place.
    FRONTEND_BASE_URL: str = "http://localhost:3000"

    # --- CORS -------------------------------------------------------------
    # NoDecode: pydantic-settings otherwise tries to JSON-decode any complex-typed
    # env var itself before our validator below ever runs, which breaks the
    # comma-separated form. NoDecode hands the raw string straight to the validator.
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # --- Rate limiting ----------------------------------------------------
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_REQUESTS: int = 100
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_AUTH_REQUESTS: int = 10
    RATE_LIMIT_AUTH_WINDOW_SECONDS: int = 60

    # --- AI ---------------------------------------------------------------
    AI_PROVIDER: AIProvider = AIProvider.MOCK
    AI_REQUEST_TIMEOUT_SECONDS: float = 30.0
    AI_MAX_TOOL_ITERATIONS: int = 6
    AI_CIRCUIT_BREAKER_THRESHOLD: int = 5
    AI_CIRCUIT_BREAKER_COOLDOWN_SECONDS: float = 60.0
    AI_PROPOSAL_TTL_SECONDS: int = 86_400  # 24 hours

    AZURE_OPENAI_ENDPOINT: str | None = None
    AZURE_OPENAI_API_VERSION: str = "2024-06-01"
    AZURE_OPENAI_DEPLOYMENT: str | None = None
    # Optional, explicit fallback only — never required. Authentication defaults to
    # Microsoft Entra ID (DefaultAzureCredential); see AzureOpenAIProvider. Setting this
    # only matters if the Azure OpenAI resource's own `local_auth_enabled` has been
    # deliberately overridden to allow it (the Terraform default is `false` in every
    # environment — see docs/infrastructure/terraform.md's Azure OpenAI section).
    AZURE_OPENAI_API_KEY: str | None = None
    # Client ID of the User Assigned Managed Identity to authenticate as when deployed
    # (Container Apps sets this from the identity Terraform already created — see
    # docs/infrastructure/terraform.md's Managed Identity section). Not a secret — an
    # identity's public application ID, not a credential. Leave unset for local
    # development: DefaultAzureCredential falls through to the developer's own
    # `az login` session when no managed identity is present to select.
    AZURE_CLIENT_ID: str | None = None

    # --- Email --------------------------------------------------------------
    EMAIL_PROVIDER: EmailProvider = EmailProvider.CONSOLE

    # --- Logging ----------------------------------------------------------
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: LogFormat = LogFormat.CONSOLE

    # ------------------------------------------------------------------ #
    # Validators
    # ------------------------------------------------------------------ #

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> object:
        """Accept a JSON array or a comma-separated string."""
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                return json.loads(raw)
            return [item.strip() for item in raw.split(",") if item.strip()]
        return value

    @field_validator("DATABASE_URL")
    @classmethod
    def _require_async_driver(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "DATABASE_URL must use the asyncpg driver, "
                "e.g. postgresql+asyncpg://user:pw@host:5432/db"
            )
        return value

    @field_validator("LOG_LEVEL")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
        upper = value.upper()
        if upper not in allowed:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(allowed)}")
        return upper

    @model_validator(mode="after")
    def _validate_provider_credentials(self) -> Settings:
        """Azure configuration is required only when Azure is actually selected.

        AZURE_OPENAI_API_KEY is deliberately *not* in this list — authentication
        defaults to Microsoft Entra ID (AzureOpenAIProvider's DefaultAzureCredential
        path), which needs no application-level credential value at all beyond the
        endpoint/deployment below. The API key remains an optional, explicit fallback,
        never a requirement.
        """
        if self.AI_PROVIDER is AIProvider.AZURE_OPENAI:
            missing = [
                name
                for name in (
                    "AZURE_OPENAI_ENDPOINT",
                    "AZURE_OPENAI_DEPLOYMENT",
                )
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(
                    f"AI_PROVIDER=azure_openai requires: {', '.join(missing)}. "
                    "Use AI_PROVIDER=mock for local development and tests."
                )
        return self

    @model_validator(mode="after")
    def _validate_jwt_secret_for_production(self) -> Settings:
        """Fail closed at startup rather than sign real tokens with a weak secret.

        Scoped to ``ENVIRONMENT=production``/``prod`` only (``is_production``) —
        local development and tests keep using the insecure fallback default or
        their own ``.env`` value, unrestricted; see docs/security.md's "Secrets"
        section for why staging isn't gated by this check yet.

        The raised message describes *why* the configured value is rejected
        (empty / a known placeholder / too short / too low-entropy) and never
        includes the value itself — it must stay actionable without becoming a
        second place the secret could leak (a crash log, a CI failure output).
        """
        if self.is_production:
            reason = _jwt_secret_weakness(self.JWT_SECRET)
            if reason is not None:
                raise ValueError(
                    f"JWT_SECRET is unsafe for ENVIRONMENT=production ({reason}). Generate a "
                    'strong secret (e.g. `python -c "import secrets; '
                    "print(secrets.token_urlsafe(64))\"`) and set it via your deployment's "
                    "secret store — never a placeholder, the development default, or a "
                    "hand-typed value. Refusing to start rather than sign tokens with it."
                )
        return self

    @property
    def sync_database_url(self) -> str:
        """Synchronous form of the URL, for tooling that cannot speak asyncpg."""
        return self.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://", 1)

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() in {"prod", "production"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()


settings = get_settings()
