"""Guards the layer boundaries described in docs/ARCHITECTURE.md."""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "forqen"
NON_UI_LAYERS = ["models", "data", "services", "ai", "assistant", "modules", "config.py", "errors.py", "app_factory.py"]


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
