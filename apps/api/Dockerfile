# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Builder: install dependencies into a virtualenv we can copy wholesale.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Build tools are needed for any sdist-only dependency; they stay in this stage.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy only the dependency manifest first, so the install layer is cached until
# dependencies actually change.
COPY pyproject.toml ./
# A minimal package tree is required for `pip install .` to resolve the project.
RUN mkdir -p app && touch app/__init__.py README.md
# The `azure` extra (openai, azure-identity) is installed unconditionally here —
# this is the real deployment image, and AzureOpenAIProvider needs both packages
# whenever AI_PROVIDER=azure_openai is actually selected at runtime. This does not
# weaken the mock-by-default posture CLAUDE.md requires: both SDKs are imported
# only inside AzureOpenAIProvider's own constructor (never at module scope), so
# AI_PROVIDER=mock still touches neither package, and neither CI nor the test
# suite builds or runs this image at all (CI installs the `dev` extra directly
# into a Python environment — see .github/workflows/api-ci.yml).
RUN pip install '.[azure]'

# ---------------------------------------------------------------------------
# Runtime: no build tools, non-root user.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# `curl` is only for the container healthcheck below.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 havbeat

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY --chown=havbeat:havbeat alembic.ini ./
COPY --chown=havbeat:havbeat alembic ./alembic
COPY --chown=havbeat:havbeat app ./app

USER havbeat

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

# The compose file overrides this to run migrations first. Kept as a sane default so the
# image is useful on its own.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
