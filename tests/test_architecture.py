"""Guards the layer boundaries described in docs/ARCHITECTURE.md.

Each guard is a function that scans a package folder and returns its violations. The tests run every guard on the
real `forqen` package (no violations allowed) and, as a companion, on a small temporary package with one violation
planted, which the guard must report. A guard that cannot fail is a bug.
"""

import ast
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "forqen"
NON_UI_LAYERS = ["models", "data", "services", "ai", "assistant", "modules", "demo", "config.py", "errors.py", "app_factory.py",
                 "demo_reset.py"]
SALES_TABLES = ("sales_orders", "sales_order_lines", "sales_import_batches")
PORT = "forqen.services.sold_quantities"


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _files(root: Path, layer: str) -> list[Path]:
    target = root / layer
    if target.is_file():
        return [target]
    return sorted(target.rglob("*.py")) if target.exists() else []


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


# ---------------------------------------------------------------------------------------------------- the guards


def ui_imports_in_backend(root: Path) -> list[str]:
    """Backend layers never import UI code (pandas is allowed for file parsing; streamlit and altair are not)."""
    out = []
    for layer in NON_UI_LAYERS:
        for path in _files(root, layer):
            bad = {n for n in _imports(path) if n.split(".")[0] in {"streamlit", "altair"} or n.startswith("forqen.frontend")}
            out += [f"{_rel(root, path)} imports UI code: {sorted(bad)}"] if bad else []
    return out


def models_depending_on_lower_layers(root: Path) -> list[str]:
    out = []
    for path in _files(root, "models"):
        bad = {n for n in _imports(path) if n.startswith(("forqen.data", "forqen.services", "forqen.ai"))}
        out += [f"{_rel(root, path)} imports {sorted(bad)}"] if bad else []
    return out


def frontend_using_repositories(root: Path) -> list[str]:
    out = []
    for path in _files(root, "frontend"):
        bad = {n for n in _imports(path) if n == "forqen.data" or n.startswith("forqen.data.")}
        out += [f"{_rel(root, path)} bypasses services: {sorted(bad)}"] if bad else []
    return out


def assistant_core_importing_modules(root: Path) -> list[str]:
    """The core is module-agnostic: modules plug in through manifests listed in forqen/assistant/plugins.py."""
    out = []
    for path in _files(root, "assistant/core"):
        bad = {n for n in _imports(path) if n.startswith(("forqen.modules", "forqen.assistant.plugins", "forqen.assistant.bridges"))}
        out += [f"{_rel(root, path)} imports module or bridge code: {sorted(bad)}"] if bad else []
    return out


def assistant_core_naming_a_module(root: Path) -> list[str]:
    """"financial year" is the shared Indian calendar (1 April – 31 March), not a module, so only whole words count."""
    out = []
    for path in _files(root, "assistant/core"):
        text = path.read_text(encoding="utf-8").lower()
        found = sorted(set(re.findall(r"\bfinance\b", text)))
        out += [f"{_rel(root, path)} mentions a specific module: {found}"] if found else []
    return out


def shared_core_importing_a_module(root: Path) -> list[str]:
    """Customers, products and suppliers live in the core so every module can share them; the core (models, data,
    services) therefore never depends on any one module."""
    out = []
    for layer in ("models", "data", "services"):
        for path in _files(root, layer):
            bad = {n for n in _imports(path) if n.startswith(("forqen.modules", "forqen.demo"))}
            out += [f"{_rel(root, path)} imports module code: {sorted(bad)}"] if bad else []
    return out


def modules_importing_each_other(root: Path) -> list[str]:
    """Modules share code only through the core (models, data, services such as services/importing)."""
    out = []
    modules_dir = root / "modules"
    for module in sorted(p.name for p in modules_dir.iterdir() if p.is_dir() and not p.name.startswith("_")):
        for path in _files(root, f"modules/{module}"):
            bad = {n for n in _imports(path) if n.startswith("forqen.modules.") and n.split(".")[2] != module}
            out += [f"{_rel(root, path)} imports another module: {sorted(bad)}"] if bad else []
    return out


def bridges_importing_module_code(root: Path) -> list[str]:
    """Bridges get figures only through the core's invoker (module tools), never by importing a module."""
    out = []
    for path in _files(root, "assistant/bridges"):
        bad = {n for n in _imports(path) if n.startswith(("forqen.modules", "forqen.assistant.plugins", "forqen.demo"))}
        out += [f"{_rel(root, path)} imports module code: {sorted(bad)}"] if bad else []
    return out


def inventory_reaching_sales_around_the_port(root: Path) -> list[str]:
    """Inventory gets quantities sold only through the shared read-only port (forqen/services/sold_quantities.py):
    it never names Sales' tables or code, and its service takes the port's interface."""
    out = []
    for path in _files(root, "modules/inventory"):
        text = path.read_text(encoding="utf-8")
        tables = [t for t in SALES_TABLES if re.search(rf"\b{t}\b", text)]
        names = re.findall(r"\b(SalesRepository|SalesService|SalesSoldQuantities)\b", text)
        bad = {n for n in _imports(path) if n.startswith("forqen.modules.sales")}
        if tables or names or bad:
            out.append(f"{_rel(root, path)} reaches Sales around the port: {sorted({*tables, *names, *bad})}")
    service = root / "modules" / "inventory" / "service.py"
    if service.exists() and PORT not in _imports(service):
        out.append(f"{_rel(root, service)} does not take quantities sold through {PORT}")
    return out


_WRITE = re.compile(r"\b(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+(\{\w*\}|\w+)", re.IGNORECASE)


def _tables(root: Path) -> set[str]:
    """Every table the migrations create."""
    return set(re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)", (root / "data" / "database.py").read_text(encoding="utf-8")))


def _modules(root: Path) -> list[str]:
    return sorted(p.name for p in (root / "modules").iterdir() if p.is_dir() and not p.name.startswith("_"))


def _written_tables(path: Path, tables: set[str]) -> set[str]:
    """Tables this file writes with SQL: named in a write statement, or, for a statement with a placeholder
    (f"DELETE FROM {table}"), every table name the file lists as a plain string."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    texts, literals = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            texts.append("".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            texts.append(node.value)
            if node.value in tables:
                literals.add(node.value)
    written = set()
    for text in texts:
        for target in _WRITE.findall(text):
            written |= literals if target.startswith("{") else {target.lower()} & tables
    return written


def table_ownership_violations(root: Path) -> list[str]:
    """Each module writes only its own tables (named <module>_...); shared tables (customers, products, suppliers,
    businesses, users, ...) are written only by the shared data layer; nothing else writes a module's tables, apart from
    the migrations in data/database.py. Reads are not restricted."""
    tables, modules = _tables(root), _modules(root)
    owner = {t: next((m for m in modules if t.startswith(f"{m}_")), None) for t in tables}
    out = []
    for path in sorted(root.rglob("*.py")):
        rel = _rel(root, path)
        parts = rel.split("/")
        module = parts[1] if parts[0] == "modules" and len(parts) > 2 else None
        for table in sorted(_written_tables(path, tables)):
            if module is not None:
                bad = owner[table] != module
            elif parts[0] == "data":
                bad = owner[table] is not None and rel != "data/database.py"
            else:
                bad = True
            if bad:
                whose = f"the {owner[table]} module's" if owner[table] else "the shared"
                out.append(f"{rel} writes {whose} table {table}")
    return out


# A format spec with a float presentation type (".1f", ",.2f", ".0%", "g"); a bare "f" writes a Decimal out in full.
_FLOAT_SPEC = re.compile(r"(?:[\d,_]*\.\d+[eEfFgG%]|^[\d,_]*[eEgG%])$")
_PERCENT_STYLE = re.compile(r"(?<!%)%[-+ #0]*\d*\.\d+[eEfFgG]")  # "%.2f" % value
_PAISE_MASK = re.compile(r"^₹?%\.2f$")  # a Streamlit input or column mask showing rupees to the paisa
_FIGURE_LAYERS = ("models", "data", "services", "assistant", "modules", "frontend")
_SHARED_HELPER = "models/money.py"  # the one place that rounds and formats figures


def _spec_text(spec: ast.AST) -> str:
    return "".join(str(v.value) for v in ast.walk(spec) if isinstance(v, ast.Constant))


def figures_formatted_without_the_shared_helper(root: Path) -> list[str]:
    """Money, percentages and ratios are rounded (half up) and formatted only by forqen/models/money.py. Anywhere else,
    float formatting (f"{x:.1f}", f"{x:.0%}", "{:.2f}".format(x), "%.2f" % x, format(x, ".1f")) and round() are not
    allowed: they round half to even on a binary float (16.25 is shown as "16.2").

    Allowed: a bare "f" (a Decimal written out in full, nothing rounded) and Streamlit's `format="%.2f"` masks for
    rupee inputs and table columns, whose values are already exact to the paisa (paise / 100), so nothing is rounded."""
    out = []
    for layer in _FIGURE_LAYERS:
        for path in _files(root, layer):
            rel = _rel(root, path)
            if rel == _SHARED_HELPER:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            masks = {id(c) for k in ast.walk(tree) if isinstance(k, ast.keyword) and k.arg == "format"
                     for c in ast.walk(k.value) if isinstance(c, ast.Constant) and _PAISE_MASK.match(str(c.value))}  # fmt: skip
            for node in ast.walk(tree):
                found = None
                if isinstance(node, ast.FormattedValue) and node.format_spec and _FLOAT_SPEC.search(_spec_text(node.format_spec)):
                    found = f"f-string format :{_spec_text(node.format_spec)}"
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "round":
                    found = "round()"
                elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "format"
                      and len(node.args) == 2 and isinstance(node.args[1], ast.Constant)
                      and _FLOAT_SPEC.search(str(node.args[1].value))):  # fmt: skip
                    found = f"format(..., {node.args[1].value!r})"
                elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in masks:
                    if any(_FLOAT_SPEC.search(m) for m in re.findall(r"\{[^{}]*:([^{}]*)\}", node.value)):
                        found = "str.format float spec"
                    elif _PERCENT_STYLE.search(node.value):
                        found = "%-style float format"
                if found:
                    out.append(f"{rel}:{node.lineno} uses {found}")
    return out


GUARDS = [ui_imports_in_backend, models_depending_on_lower_layers, frontend_using_repositories, assistant_core_importing_modules,
          assistant_core_naming_a_module, shared_core_importing_a_module, modules_importing_each_other,
          bridges_importing_module_code, inventory_reaching_sales_around_the_port, table_ownership_violations,
          figures_formatted_without_the_shared_helper]  # fmt: skip


@pytest.mark.parametrize("guard", GUARDS, ids=lambda g: g.__name__)
def test_the_real_package_has_no_violations(guard):
    assert guard(PACKAGE) == []


def test_the_port_is_supplied_by_sales_in_the_app(settings):
    from forqen.app_factory import build_services
    from forqen.modules.sales.sold_quantities import SalesSoldQuantities

    assert isinstance(build_services(settings).inventory._sales, SalesSoldQuantities)


# ---------------------------------------------------------------------------------------------------- companions


def _package(tmp_path: Path, files: dict[str, str]) -> Path:
    """A minimal package tree: an innocent file in every layer the guards scan, plus the planted files."""
    root = tmp_path / "forqen"
    innocent = {
        "models/x.py": "from forqen.errors import ValidationError\n", "data/x.py": "import sqlite3\n",
        "services/x.py": "from forqen.data.x import y\n", "frontend/x.py": "import streamlit\n",
        "assistant/core/x.py": "import re  # financial year\n", "assistant/bridges/x.py": "from forqen.assistant.core import x\n",
        "modules/alpha/x.py": "from forqen.modules.alpha import y\n", "modules/beta/x.py": "import json\n",
        "modules/inventory/service.py": f"from {PORT} import SoldQuantitiesReader\n",
        "data/database.py": 'SCHEMA = "CREATE TABLE alpha_things (id); CREATE TABLE beta_things (id); CREATE TABLE customers (id)"\n',
        "data/y.py": 'SQL = "DELETE FROM customers WHERE business_id = ?"\n',  # the shared data layer writes shared tables
        "modules/alpha/y.py": 'SQL = "INSERT INTO alpha_things (id) VALUES (?)"\n',  # a module writes its own tables
        "frontend/y.py": 'def show(st, d, n):\n    st.number_input("Amount (₹)", format="%d" if n else "%.2f")\n'
                         '    return format(d, "f")\n',  # a paise mask and a Decimal written out in full are allowed
    }  # fmt: skip
    for rel, source in {**innocent, **files}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return root


VIOLATIONS = [
    (ui_imports_in_backend, {"services/bad.py": "import streamlit as st\n"}),
    (ui_imports_in_backend, {"modules/beta/bad.py": "from forqen.frontend.state import x\n"}),
    (models_depending_on_lower_layers, {"models/bad.py": "from forqen.data.parties import ProductRepository\n"}),
    (frontend_using_repositories, {"frontend/bad.py": "from forqen.data.parties import ProductRepository\n"}),
    (assistant_core_importing_modules, {"assistant/core/bad.py": "from forqen.modules.alpha import tools\n"}),
    (assistant_core_importing_modules, {"assistant/core/bad.py": "import forqen.assistant.bridges.x\n"}),
    (assistant_core_naming_a_module, {"assistant/core/bad.py": "# send money questions to Finance first\n"}),
    (assistant_core_naming_a_module, {"assistant/core/bad.py": "LABEL = 'Finance'\n"}),
    (shared_core_importing_a_module, {"data/bad.py": "from forqen.modules.alpha.models import Thing\n"}),
    (shared_core_importing_a_module, {"services/bad.py": "from forqen.demo.profiles import generate\n"}),
    (modules_importing_each_other, {"modules/beta/bad.py": "from forqen.modules.alpha.service import AlphaService\n"}),
    (bridges_importing_module_code, {"assistant/bridges/bad.py": "from forqen.modules.alpha import service\n"}),
    (inventory_reaching_sales_around_the_port, {"modules/inventory/bad.py": "SQL = 'SELECT quantity FROM sales_order_lines'\n"}),
    (inventory_reaching_sales_around_the_port, {"modules/inventory/bad.py": "from forqen.modules.sales.repository import SalesRepository\n"}),
    (inventory_reaching_sales_around_the_port, {"modules/inventory/service.py": "class InventoryService:\n    pass\n"}),
    (table_ownership_violations, {"modules/beta/bad.py": 'SQL = "UPDATE alpha_things SET x = NULL WHERE id = ?"\n'}),
    (table_ownership_violations, {"modules/alpha/bad.py": 'SQL = "INSERT INTO customers (name) VALUES (?)"\n'}),
    (table_ownership_violations, {"modules/beta/bad.py": 'TABLES = ("beta_things", "alpha_things")\n'
                                                         "def wipe(conn):\n"
                                                         "    for t in TABLES:\n"
                                                         '        conn.execute(f"DELETE FROM {t} WHERE business_id = ?")\n'}),
    (table_ownership_violations, {"services/bad.py": 'SQL = "DELETE FROM customers WHERE id = ?"\n'}),
    (figures_formatted_without_the_shared_helper, {"modules/alpha/bad.py": 'def margin(p):\n    return f"{p:.1f}%"\n'}),
    (figures_formatted_without_the_shared_helper, {"modules/beta/bad.py": 'def share(p):\n    return f"{p:.0%}"\n'}),
    (figures_formatted_without_the_shared_helper, {"assistant/core/bad.py": "def pct(x):\n    return round(x, 1)\n"}),
    (figures_formatted_without_the_shared_helper, {"frontend/bad.py": 'def rupees(x):\n    return "₹{:,.2f}".format(x)\n'}),
    (figures_formatted_without_the_shared_helper, {"services/bad.py": 'def rupees(x):\n    return "%.2f" % x\n'}),
    (figures_formatted_without_the_shared_helper, {"frontend/bad.py": 'def pct(x):\n    return format(x, ".1%")\n'}),
]


def test_the_innocent_package_passes_every_guard(tmp_path):
    root = _package(tmp_path, {})
    assert {g.__name__: g(root) for g in GUARDS} == {g.__name__: [] for g in GUARDS}


@pytest.mark.parametrize("guard, planted", VIOLATIONS, ids=[f"{g.__name__}-{i}" for i, (g, _) in enumerate(VIOLATIONS)])
def test_every_guard_fails_on_a_planted_violation(tmp_path, guard, planted):
    found = guard(_package(tmp_path, planted))
    assert found, f"{guard.__name__} did not report the planted violation"
    assert any(Path(rel).name in message for rel in planted for message in found)


def test_every_guard_has_a_companion():
    assert {g for g, _ in VIOLATIONS} == set(GUARDS)
