"""Guards the layer boundaries described in docs/ARCHITECTURE.md."""

import ast
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "forqen"
NON_UI_LAYERS = ["models", "data", "services", "ai", "assistant", "modules", "config.py", "errors.py", "app_factory.py",
                 "demo_reset.py"]


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _files(layer: str) -> list[Path]:
    target = PACKAGE / layer
    return [target] if target.is_file() else sorted(target.rglob("*.py"))


@pytest.mark.parametrize("layer", NON_UI_LAYERS)
def test_backend_layers_do_not_depend_on_the_ui(layer):
    for path in _files(layer):
        # pandas is allowed (file parsing in the finance importer); UI libraries are not.
        bad = {name for name in _imports(path) if name.split(".")[0] in {"streamlit", "altair"}
               or name.startswith("forqen.frontend")}  # fmt: skip
        assert not bad, f"{path.relative_to(PACKAGE)} imports UI code: {bad}"


def test_models_do_not_depend_on_data_or_services():
    for path in _files("models"):
        bad = {name for name in _imports(path) if name.startswith(("forqen.data", "forqen.services", "forqen.ai"))}
        assert not bad, f"{path.relative_to(PACKAGE)} imports {bad}"


def test_frontend_does_not_use_repositories_directly():
    for path in _files("frontend"):
        bad = {name for name in _imports(path) if name.startswith("forqen.data")}
        assert not bad, f"{path.relative_to(PACKAGE)} bypasses services: {bad}"


def test_assistant_core_never_imports_modules():
    """The core is module-agnostic: modules plug in through manifests listed in forqen/assistant/plugins.py."""
    core = _files("assistant/core")
    assert core, "forqen/assistant/core is missing"
    for path in core:
        bad = {name for name in _imports(path) if name.startswith(("forqen.modules", "forqen.assistant.plugins"))}
        assert not bad, f"{path.relative_to(PACKAGE)} imports module code: {bad}"


def test_assistant_core_never_names_a_module():
    for path in _files("assistant/core"):
        # "financial year" is the shared Indian calendar (1 April – 31 March), not a module.
        text = path.read_text(encoding="utf-8").lower()
        assert not re.search(r"finance", text), f"{path.relative_to(PACKAGE)} mentions a specific module"
