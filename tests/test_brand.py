"""The product name is written "ForQen" wherever people can see it (docs/design/DESIGN.md). Code names stay as they are:
the forqen package, FORQEN_ settings, file names such as data/forqen.db, and logger names."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BRAND = "ForQen"
# The word in any case, but not as part of a code name: forqen.db, forqen/..., FORQEN_SETTING, forqen-logo, ForqenError,
# `forqen` in backticks, or "the forqen package".
WORD = re.compile(r"(?<![\w./\\`-])forqen(?![\w/\\`-]|\.\w| package)", re.IGNORECASE)


def misspelled(text: str) -> list[str]:
    """Every way `text` writes the product name other than "ForQen"."""
    return [m[0] for m in WORD.finditer(text) if m[0] != BRAND]


def _catalog_texts():
    for path in sorted((PROJECT_ROOT / "forqen" / "i18n" / "catalogs").glob("*.json")):
        for key, value in json.loads(path.read_text(encoding="utf-8")).items():
            yield f"{path.name}:{key}", value["text"] if isinstance(value, dict) else value


def _python_sentences():
    """String literals with a space in them (sentences people can read), from the app and the tools."""
    for folder in ("forqen", "tools"):
        for path in sorted((PROJECT_ROOT / folder).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and " " in node.value and "(?:" not in node.value:  # not a regex
                    yield f"{path.relative_to(PROJECT_ROOT)}:{node.lineno}", node.value


def _documents():
    for path in [PROJECT_ROOT / "README.md", PROJECT_ROOT / ".env.example", *sorted((PROJECT_ROOT / "docs").rglob("*.md")),
                 *sorted((PROJECT_ROOT / "static").rglob("*.txt"))]:  # fmt: skip
        yield str(path.relative_to(PROJECT_ROOT)), path.read_text(encoding="utf-8")


def test_the_checker_catches_every_other_spelling():
    assert misspelled("Welcome to Forqen.") == ["Forqen"]
    assert misspelled("FORQEN keeps your records") == ["FORQEN"]
    assert misspelled("forqen and forQen") == ["forqen", "forQen"]
    assert misspelled("ForQen, FORQEN_DEMO_MODE, data/forqen.db, forqen.frontend, forqen-logo.png, ForqenError, `forqen`") == []
    assert misspelled("the forqen package, and forqen.") == ["forqen"]


def test_translations_write_the_name_forqen():
    problems = [(where, misspelled(text)) for where, text in _catalog_texts() if misspelled(text)]
    assert not problems, problems[:20]


def test_sentences_in_the_code_write_the_name_forqen():
    problems = [(where, misspelled(text)) for where, text in _python_sentences() if misspelled(text)]
    assert not problems, problems[:20]


def test_docs_write_the_name_forqen():
    problems = [(where, misspelled(text)) for where, text in _documents() if misspelled(text)]
    assert not problems, problems[:20]


# ---- Phase 8.2: one ForQen logo everywhere (design/brand.py, models/pdf_brand.py)
def test_the_logo_files_exist_and_the_apricot_square_is_gone():
    from forqen.frontend.design.brand import MARK_DARK, MARK_LIGHT, STARBURST

    for path in (MARK_DARK, MARK_LIGHT, STARBURST):
        assert path.exists() and path.stat().st_size > 500, path
    root = Path(__file__).resolve().parent.parent
    assert not (root / "assets" / "brand" / "forqen-mark.svg").exists()


def test_every_place_uses_the_shared_logo():
    root = Path(__file__).resolve().parent.parent / "forqen"
    read = lambda rel: (root / rel).read_text(encoding="utf-8")  # noqa: E731
    assert "logo_html" in read("frontend/pages/night.py")  # welcome, log in, sign up
    assert "logo_html" in read("frontend/pages/error_page.py")
    main = read("frontend/main.py")
    assert "page_icon=str(MARK)" in main and "st.logo(str(MARK)" in main and "MARK = MARK_LIGHT" in main
    for maker in ("modules/finance/pdf.py", "modules/admin/payslip.py", "modules/finance/ca_pack_files.py"):
        assert "onFirstPage=brand_footer, onLaterPages=brand_footer" in read(maker), maker


def test_the_logo_reads_in_light_and_dark():
    from forqen.frontend.design.brand import logo_html, logo_variables
    from forqen.frontend.design.theme import stylesheet

    assert logo_variables("light") != logo_variables("dark")
    assert 'aria-label="ForQen"' in logo_html()
    for mode in ("light", "dark", "system"):
        css = stylesheet(mode)
        assert "--fq-logo-img" in css and "--fq-starburst" in css


def test_pdfs_carry_the_logo_footer():
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import Paragraph, SimpleDocTemplate
    from reportlab.lib.styles import getSampleStyleSheet

    from forqen.models.pdf_brand import brand_footer
    from forqen.models.pdf_fonts import register_fonts

    register_fonts()
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build([Paragraph("x", getSampleStyleSheet()["Normal"])], onFirstPage=brand_footer)
    assert b"/Image" in buffer.getvalue() or b"/XObject" in buffer.getvalue()
