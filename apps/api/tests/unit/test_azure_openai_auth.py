"""Azure OpenAI authentication: Microsoft Entra ID by default, API key as an explicit
fallback only.

None of these tests make a real network call, need a real Azure identity, or require the
optional `openai`/`azure-identity` packages to actually be installed — this repo's own CI
installs only the `dev` extra (see .github/workflows/api-ci.yml), and these tests must
give real coverage there, not silently skip via `pytest.importorskip`. Both SDKs are faked
by registering plain `types.ModuleType` stand-ins directly in `sys.modules` (see
`credential_spy`/`fake_openai_client_kwargs` below) — this works whether or not the real
packages happen to be installed in the environment running the tests, and `monkeypatch`
restores whatever was in `sys.modules` beforehand once each test ends.

Constructing `azure.identity.aio.DefaultAzureCredential` and wrapping it in
`get_bearer_token_provider` does not itself acquire a token (verified:
`_build_azure_ad_token_provider`'s own docstring) and `openai.AsyncAzureOpenAI` does no
network I/O at construction time either — both fakes only need to record their
constructor arguments to faithfully stand in for what these tests check.
"""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from app.ai.provider import (
    AZURE_OPENAI_TOKEN_SCOPE,
    AzureOpenAIProvider,
    _build_azure_ad_token_provider,
)
from app.core.config import AIProvider, Settings
from app.core.exceptions import AIUnavailableError


def _azure_settings(**overrides: Any) -> Settings:
    """A Settings instance selecting AI_PROVIDER=azure_openai, isolated from the real
    environment (`_env_file=None`) and from any ambient OS env var — see test_config.py's
    own docstring for why `_env_file=None` matters here too.
    """
    defaults: dict[str, Any] = {
        "_env_file": None,
        "AI_PROVIDER": AIProvider.AZURE_OPENAI,
        "AZURE_OPENAI_ENDPOINT": "https://example-resource.openai.azure.com/",
        "AZURE_OPENAI_DEPLOYMENT": "chat",
    }
    defaults.update(overrides)
    return Settings(**defaults)


class _FakeCredential:
    """Stands in for azure.identity.aio.DefaultAzureCredential — records its kwargs."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs


class _CredentialSpy:
    """Records every call made to the two azure-identity entry points this module uses."""

    def __init__(self) -> None:
        self.credential_kwargs: dict[str, Any] | None = None
        self.token_provider_args: tuple[Any, tuple[str, ...]] | None = None

    def default_credential(self, **kwargs: Any) -> _FakeCredential:
        self.credential_kwargs = kwargs
        return _FakeCredential(**kwargs)

    def get_bearer_token_provider(self, credential: Any, *scopes: str) -> Any:
        self.token_provider_args = (credential, scopes)

        async def _token_provider() -> str:  # pragma: no cover - never actually awaited
            return "fake-token"

        return _token_provider


@pytest.fixture
def credential_spy(monkeypatch: pytest.MonkeyPatch) -> _CredentialSpy:
    """Injects a fake `azure.identity.aio` module into `sys.modules` for one test.

    Deliberately **not** `pytest.importorskip("azure.identity.aio")` + patching the real
    module: this repo's own CI installs only the `dev` extra, never `azure` (see
    .github/workflows/api-ci.yml and this module's own layering-test guarantee that
    neither `openai` nor `azure-identity` is required for the app or its tests to work).
    `importorskip` would silently skip these tests in exactly the environment meant to
    catch a regression here. Registering fake modules directly in `sys.modules` makes
    `_build_azure_ad_token_provider`'s own `from azure.identity.aio import ...` resolve to
    the fake regardless of whether the real package is installed at all — `monkeypatch`
    restores whatever was in `sys.modules` before this fixture ran (the real cached module
    if a dev environment has it installed, or nothing) once the test ends.
    """
    spy = _CredentialSpy()

    fake_aio = types.ModuleType("azure.identity.aio")
    fake_aio.DefaultAzureCredential = spy.default_credential  # type: ignore[attr-defined]
    fake_aio.get_bearer_token_provider = spy.get_bearer_token_provider  # type: ignore[attr-defined]

    fake_identity = types.ModuleType("azure.identity")
    fake_identity.aio = fake_aio  # type: ignore[attr-defined]

    fake_azure = types.ModuleType("azure")
    fake_azure.identity = fake_identity  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "azure", fake_azure)
    monkeypatch.setitem(sys.modules, "azure.identity", fake_identity)
    monkeypatch.setitem(sys.modules, "azure.identity.aio", fake_aio)

    return spy


@pytest.fixture
def fake_openai_client_kwargs(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Injects a fake `openai` module the same way `credential_spy` fakes azure-identity —
    for the identical reason: CI installs neither, and "provider initialization" tests must
    actually run there, not silently skip. `AsyncAzureOpenAI` itself does no network I/O at
    construction time (only real completion calls do), so a fake that just records its
    constructor kwargs is a faithful enough stand-in for what these tests check.
    """
    captured: dict[str, Any] = {}

    class _FakeAsyncAzureOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    fake_openai = types.ModuleType("openai")
    fake_openai.AsyncAzureOpenAI = _FakeAsyncAzureOpenAI  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openai", fake_openai)

    return captured


# --------------------------------------------------------------------------- #
# Credential construction
# --------------------------------------------------------------------------- #


def test_credential_construction_requests_the_cognitive_services_scope(
    credential_spy: _CredentialSpy,
) -> None:
    cfg = _azure_settings()
    _build_azure_ad_token_provider(cfg)

    assert credential_spy.token_provider_args is not None
    _credential, scopes = credential_spy.token_provider_args
    assert scopes == (AZURE_OPENAI_TOKEN_SCOPE,)
    assert AZURE_OPENAI_TOKEN_SCOPE == "https://cognitiveservices.azure.com/.default"


def test_local_developer_authentication_path_passes_no_client_id(
    credential_spy: _CredentialSpy,
) -> None:
    """Local dev: AZURE_CLIENT_ID unset — DefaultAzureCredential falls through its own
    chain (to the developer's `az login` session via AzureCliCredential) with no
    managed-identity client ID to select.
    """
    cfg = _azure_settings(AZURE_CLIENT_ID=None)
    _build_azure_ad_token_provider(cfg)

    assert credential_spy.credential_kwargs == {"managed_identity_client_id": None}


def test_managed_identity_configuration_passes_the_configured_client_id(
    credential_spy: _CredentialSpy,
) -> None:
    """Deployed: AZURE_CLIENT_ID set (by Container Apps, from Phase 5B's identity output)
    — threaded straight through to DefaultAzureCredential's own UAMI-selection kwarg.
    """
    cfg = _azure_settings(AZURE_CLIENT_ID="11111111-2222-3333-4444-555555555555")
    _build_azure_ad_token_provider(cfg)

    assert credential_spy.credential_kwargs == {
        "managed_identity_client_id": "11111111-2222-3333-4444-555555555555"
    }


def test_credential_construction_reaches_no_network(credential_spy: _CredentialSpy) -> None:
    """Constructing the credential and wrapping it in a token provider must not itself
    require network access or a real identity — only actually calling the returned
    callable would (and nothing here does that).
    """
    cfg = _azure_settings()
    provider = _build_azure_ad_token_provider(cfg)
    assert callable(provider)


def test_missing_azure_identity_extra_raises_actionable_unavailable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without AZURE_OPENAI_API_KEY and without the azure-identity package installed, the
    failure must be an AIUnavailableError naming the fix — not an unhandled ImportError.
    """
    import builtins

    real_import = builtins.__import__

    def _blocked(name: str, *args: object, **kwargs: object):  # noqa: ANN202
        if name.startswith("azure"):
            raise ImportError("azure-identity is not installed (simulated)")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", _blocked)

    with pytest.raises(AIUnavailableError, match="azure-identity"):
        _build_azure_ad_token_provider(_azure_settings())


# --------------------------------------------------------------------------- #
# Provider initialization
# --------------------------------------------------------------------------- #


def test_provider_initializes_via_entra_id_when_no_api_key_is_set(
    credential_spy: _CredentialSpy,
    fake_openai_client_kwargs: dict[str, Any],
) -> None:
    """The default path: no AZURE_OPENAI_API_KEY at all — construction must succeed,
    never even attempt to read one, and hand the SDK a token provider, not a key.
    """
    cfg = _azure_settings()
    assert cfg.AZURE_OPENAI_API_KEY is None

    provider = AzureOpenAIProvider(cfg)

    assert provider.name == "azure_openai"
    assert provider.model == "chat"
    # The Entra ID path was actually exercised, not silently skipped.
    assert credential_spy.token_provider_args is not None
    assert "azure_ad_token_provider" in fake_openai_client_kwargs
    assert "api_key" not in fake_openai_client_kwargs


def test_provider_prefers_explicit_api_key_over_entra_id_when_both_could_apply(
    credential_spy: _CredentialSpy,
    fake_openai_client_kwargs: dict[str, Any],
) -> None:
    """An explicitly-set API key is an intentional override — the credential path must
    not be built at all in that case (never both, never a silent preference the operator
    didn't ask for).
    """
    cfg = _azure_settings(AZURE_OPENAI_API_KEY="test-only-key-not-a-real-secret")

    provider = AzureOpenAIProvider(cfg)

    assert provider.name == "azure_openai"
    assert credential_spy.credential_kwargs is None
    assert credential_spy.token_provider_args is None
    assert fake_openai_client_kwargs.get("api_key") == "test-only-key-not-a-real-secret"
    assert "azure_ad_token_provider" not in fake_openai_client_kwargs


def test_provider_raises_when_endpoint_is_missing() -> None:
    # AI_PROVIDER=mock here deliberately: Settings' own cross-field validator already
    # requires ENDPOINT+DEPLOYMENT whenever AI_PROVIDER=azure_openai is actually
    # *selected* (see test_config.py), so a missing endpoint with that provider selected
    # never reaches AzureOpenAIProvider's own constructor at all. This test targets the
    # constructor's own independent guard — it must refuse to build a client from
    # incomplete configuration regardless of which provider Settings currently selects.
    cfg = _azure_settings(AI_PROVIDER=AIProvider.MOCK, AZURE_OPENAI_ENDPOINT=None)
    with pytest.raises(AIUnavailableError):
        AzureOpenAIProvider(cfg)


def test_provider_raises_when_deployment_is_missing() -> None:
    cfg = _azure_settings(AI_PROVIDER=AIProvider.MOCK, AZURE_OPENAI_DEPLOYMENT=None)
    with pytest.raises(AIUnavailableError):
        AzureOpenAIProvider(cfg)


def test_provider_no_longer_requires_an_api_key(
    credential_spy: _CredentialSpy, fake_openai_client_kwargs: dict[str, Any]
) -> None:
    """The specific regression this migration exists to prevent: constructing the real
    provider with endpoint+deployment but *no* API key must succeed via Entra ID, not
    raise for a missing key the way it used to.
    """
    cfg = _azure_settings()
    assert cfg.AZURE_OPENAI_API_KEY is None

    AzureOpenAIProvider(cfg)  # must not raise


# --------------------------------------------------------------------------- #
# Existing mock provider behaviour, unaffected
# --------------------------------------------------------------------------- #


def test_build_provider_still_defaults_to_mock() -> None:
    from app.ai.provider import MockLLMProvider, build_provider

    cfg = Settings(_env_file=None, AI_PROVIDER=AIProvider.MOCK, JWT_SECRET="test-secret")
    provider = build_provider(cfg)
    assert isinstance(provider, MockLLMProvider)
    assert provider.name == "mock"
