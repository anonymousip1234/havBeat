"""Static enforcement of the layering rules.

Rule 5 is the one that actually needs a test: nothing outside ``app/ai`` may import from
``app/ai``. A violation would invert the dependency and let the domain depend on the model
layer, at which point "the AI can only reach data through validated service functions" stops
being true. Reviews miss this; an AST sweep does not.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parents[2] / "app"

#: Packages that form the domain. None of these may reach into the AI layer.
DOMAIN_PACKAGES = ("services", "repositories", "models", "db", "core", "schemas")


def python_files(*relative: str) -> list[Path]:
    files: list[Path] = []
    for part in relative:
        files.extend(sorted((APP_ROOT / part).rglob("*.py")))
    return files


def _names_from(node: ast.AST) -> set[str]:
    names: set[str] = set()
    if isinstance(node, ast.Import):
        names.update(alias.name for alias in node.names)
    elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
        names.add(node.module)
    return names


def imported_modules(path: Path) -> set[str]:
    """Every module imported anywhere in the file, including inside functions.

    Layering violations count wherever they appear — deferring an illegal import into a
    function body does not make the dependency go away.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        names |= _names_from(node)
    return names


def module_scope_imports(path: Path) -> set[str]:
    """Only imports that execute at import time.

    A function-scoped import is materially different: it does not run unless that code path
    is taken, which is precisely how the optional `openai` dependency stays optional.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in tree.body:
        names |= _names_from(node)
        # `if TYPE_CHECKING:` / `try: import ... except ImportError:` blocks at module level.
        if isinstance(node, ast.If | ast.Try):
            for child in ast.walk(node):
                names |= _names_from(child)
    return names


@pytest.mark.parametrize("path", python_files(*DOMAIN_PACKAGES), ids=lambda p: p.name)
def test_domain_never_imports_the_ai_layer(path: Path) -> None:
    offenders = {name for name in imported_modules(path) if name.startswith("app.ai")}
    assert not offenders, (
        f"{path.relative_to(APP_ROOT.parent)} imports {sorted(offenders)}. "
        "The domain must not depend on app/ai; the dependency runs the other way."
    )


@pytest.mark.parametrize("path", python_files("api"), ids=lambda p: p.name)
def test_routers_only_touch_the_ai_layer_through_the_assistant(path: Path) -> None:
    """Routers may use `app.ai.assistant`, but must not reach into its internals.

    Wiring a router straight to the orchestrator or a provider would bypass the
    conversation/proposal bookkeeping that makes AI actions auditable.
    """
    allowed = {"app.ai.assistant"}
    offenders = {
        name for name in imported_modules(path) if name.startswith("app.ai") and name not in allowed
    }
    assert not offenders, (
        f"{path.relative_to(APP_ROOT.parent)} imports {sorted(offenders)}. "
        "Routers should go through app.ai.assistant."
    )


def test_repositories_do_not_import_services() -> None:
    """Data access must not call business logic — that inverts the layering."""
    for path in python_files("repositories"):
        offenders = {name for name in imported_modules(path) if name.startswith("app.services")}
        assert not offenders, f"{path.name} imports {sorted(offenders)}"


def test_models_do_not_import_repositories_or_services() -> None:
    for path in python_files("models"):
        offenders = {
            name
            for name in imported_modules(path)
            if name.startswith(("app.services", "app.repositories", "app.api"))
        }
        assert not offenders, f"{path.name} imports {sorted(offenders)}"


def test_ai_tools_go_through_services_not_repositories_for_owned_data() -> None:
    """Tools must call services, so they inherit the one validated code path.

    A tool reaching straight into a repository would skip the service's business rules —
    exactly the divergence between the AI and REST paths that rule 5 exists to prevent.
    The goal repository is permitted for read-only ownership resolution.
    """
    permitted_repos = {"app.repositories.ai", "app.repositories.goal"}
    for path in python_files("ai/tools"):
        offenders = {
            name
            for name in imported_modules(path)
            if name.startswith("app.repositories") and name not in permitted_repos
        }
        assert not offenders, (
            f"{path.name} imports {sorted(offenders)}; call an app.services function instead."
        )


def test_optional_ai_sdks_are_never_imported_at_module_scope() -> None:
    """`AI_PROVIDER=mock` must work with `openai` and `azure-identity` absent entirely.

    A module-scope `import openai` or `import azure...` anywhere would make an optional
    dependency mandatory and break the guarantee that tests and CI need no Azure
    credentials. `azure-identity` (Microsoft Entra ID authentication for
    `AzureOpenAIProvider`) is exactly as optional as `openai` always was — same reasoning,
    same enforcement.
    """
    for path in python_files("ai", "services", "api", "core"):
        for name in module_scope_imports(path):
            assert not name.startswith(("openai", "azure")), (
                f"{path.name} imports {name} at module scope; import it inside the "
                "AzureOpenAIProvider constructor (or _build_azure_ad_token_provider) instead."
            )


def test_app_imports_cleanly_without_the_optional_ai_sdks() -> None:
    """Importing the whole app must not require `openai` or `azure-identity` to be installed.

    Simulated by blocking both packages in `sys.modules` and re-importing the AI layer —
    together, since a real fresh install without the `azure` extra lacks both at once.
    """
    import builtins
    import importlib

    real_import = builtins.__import__

    def _blocked(name: str, *args: object, **kwargs: object):  # noqa: ANN202
        if name.startswith(("openai", "azure")):
            raise ImportError(f"{name} is not installed (simulated)")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    builtins.__import__ = _blocked
    try:
        for module in ("app.ai.provider", "app.ai.orchestrator", "app.ai.assistant", "app.main"):
            importlib.reload(importlib.import_module(module))
    finally:
        builtins.__import__ = real_import
