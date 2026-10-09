"""The AI-first Home page, Documents, Insights and Transactions pages in a real Streamlit runtime."""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT

APP = str(PROJECT_ROOT / "app.py")


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def html(at) -> str:
    return "\n".join(str(getattr(h, "proto", "")) for h in at.get("html"))


def text(at) -> str:
    return html(at) + "\n".join(m.value for m in at.markdown) + "\n".join(c.value for c in at.caption)


def test_home_is_the_default_page_with_hero_prompts_and_tools():
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    page = html(at)
    assert "What would you like to understand about your business?" in page
    assert "data:image/png;base64" in page  # the provided Forqen logo
    assert "AI not configured" in page and "Verified figures still work" in page
    labels = [b.label for b in at.button]
    for prompt in ("Analyse my financial performance.", "Explain my revenue and expenses.", "Identify unusual transactions.",
                   "Review my outstanding invoices.", "Calculate my advertising performance.",
                   "Generate a monthly financial report."):  # fmt: skip
        assert prompt in labels
    assert len(at.get("chat_input")) == 1
    assert "No financial records yet" in page  # no invented numbers


def _page(page_name: str, seed: str) -> None:
    from datetime import date

    import streamlit as st

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import home
    from forqen.frontend.pages.finance import documents, insights, transactions
    from forqen.frontend.state import get_services
    from forqen.modules.finance.documents import samples
    from forqen.modules.finance.documents.review import initial_rows

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    if seed == "statement" and not st.session_state.get("seeded") and services.finance.data_state(ctx).is_empty:
        st.session_state["seeded"] = True
        data = samples.bank_statement_csv()
        doc = services.documents.analyse(ctx, "stmt.csv", data)
        services.documents.import_approved(ctx, doc, data, initial_rows(doc), confirmed=True)
    if seed == "inbox" and not st.session_state.get("seeded"):
        st.session_state["seeded"] = True
        st.session_state["fq_doc_inbox"] = [("stmt.csv", samples.bank_statement_csv())]
    {"home": home, "documents": documents, "insights": insights, "transactions": transactions}[page_name].render(services, ctx)


def run(page, seed=""):
    at = AppTest.from_function(_page, args=(page, seed), default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_prompt_without_ai_shows_labelled_verified_figures():
    at = run("home", "statement")
    next(b for b in at.button if b.label == "Review my outstanding invoices.").click().run()
    assert not at.exception
    page = text(at)
    assert "Verified figures · no AI" in page
    assert "no AI was used" in page
    assert len(at.chat_message) == 2


def test_document_review_from_the_home_attachment_and_import():
    at = run("documents", "inbox")
    page = text(at)
    assert "What Forqen found in stmt.csv" in page
    assert at.selectbox[0].value.value == "bank_statement"
    assert any(m.label == "Records found" and m.value == "9" for m in at.metric)
    assert "Balances reconcile" in page
    import_button = next(b for b in at.button if b.label.startswith("Import 9 records"))
    assert import_button.disabled  # confirmation required first
    next(c for c in at.checkbox if c.label.startswith("I have reviewed these records")).check().run()
    next(b for b in at.button if b.label.startswith("Import 9 records")).click().run()
    assert not at.exception
    assert any("Imported 9 records from stmt.csv" in s.value for s in at.success)


def test_imported_statement_reaches_transactions_and_insights():
    at = run("transactions", "statement")
    table = at.dataframe[0].value
    assert len(table) == 9 and set(table["Source"]) == {"stmt.csv"}
    assert "Classify bank movements" in html(at)
    insights_page = run("insights", "statement")
    assert "not classified yet" in html(insights_page)
