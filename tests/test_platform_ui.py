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


def test_home_dashboard_has_ai_card_prompts_and_honest_empty_states():
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    page = html(at)
    assert "Ask anything about your business." in page and "Assistant" in page  # the Assistant card (Home.dc.html)
    assert "Asha." in page and "fq-headline" in page  # the two tone greeting
    assert "answers come from your verified records only" in page  # AI is off: said on the card
    labels = [b.label for b in at.button]
    # A business with no records yet (Phase 8.2): questions that work before data exists, no figure cards at all.
    for prompt in ("How do I import my bank statement?", "What can ForQen do for my shop?"):
        assert prompt in labels
    assert "Ask" in labels and at.text_input(key="fq_home_question") is not None
    assert "ll see here" in page  # the preview of what Home will show
    assert 'class=\\"v\\">—</span>' not in page and "₹" not in page  # no invented numbers, and no cards of "—"


def _home_with_data(period: str) -> None:
    from datetime import date

    import streamlit as st

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import home
    from forqen.frontend.state import get_services

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    if services.finance.data_state(ctx).is_empty:
        services.finance.load_demo_data(ctx, months=3)  # last month and the month before are enough to compare
    st.session_state.setdefault("fq_home_period", period)
    home.render(services, ctx)


@pytest.mark.slow
def test_home_kpis_follow_the_selected_period_and_compare_only_with_real_data():
    from forqen.assistant.core.periods import PeriodName
    from forqen.modules.finance.calculations import TransactionFilter

    at = AppTest.from_function(_home_with_data, args=(PeriodName.LAST_MONTH,), default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    page = html(at)
    # Expected figures from the same calculation engine, for September 2026 (last month).
    from datetime import date

    from forqen.app_factory import build_services
    from forqen.modules.finance.money import format_inr

    services = build_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    sept = services.finance.overview(ctx, TransactionFilter(date(2026, 9, 1), date(2026, 9, 30))).totals
    assert format_inr(sept.revenue_paise) in page and format_inr(sept.net_profit_paise) in page
    assert "Revenue received" in page and "Customers owe you" in page and "Lowest cash, next 30 days" in page
    assert "Money in and out" in page and "Last month" in page  # the chosen period, under the revenue figure
    assert 'class=\\"fq-delta' not in page  # no percentage changes on Home (Home.dc.html shows the figures only)

    at = AppTest.from_function(_home_with_data, args=(PeriodName.ALL,), default_timeout=30)
    at.run()
    assert "All dates" in html(at)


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
    if st.session_state.get("fq_pending_prompt"):  # the app switches to the Assistant page, which answers the question
        from forqen.frontend.pages import assistant

        assistant.render(services, ctx)


def run(page, seed=""):
    at = AppTest.from_function(_page, args=(page, seed), default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


@pytest.mark.slow
def test_a_suggested_prompt_with_a_template_is_answered_at_once_and_labelled_as_forqens():
    at = run("home", "statement")
    next(b for b in at.button if b.label == "Review my outstanding invoices.").click().run()
    assert not at.exception
    page = text(at)
    assert "Verified answer" in page
    assert "AI written" not in page and "As of " in page  # the period it covers, first
    assert "fq-user-bubble" in page and "Review my outstanding invoices." in page  # the question, then the answer card
    assert "Written by ForQen from your records. Nothing was sent to the AI." in page


def test_a_question_without_a_template_and_without_ai_shows_labelled_verified_figures():
    at = run("home", "statement")
    at.text_input(key="fq_home_question").input("Tell me everything about my cash and invoices")
    next(b for b in at.button if b.label == "Ask").click().run()  # asked on Home…
    assert not at.exception
    page = text(at)
    assert "Verified figures" in page and "no AI was used" in page  # …answered on the Assistant page
    assert "Show the numbers" in [b.label for b in at.button]  # the quiet row under the answer (Phase 8.3)


def test_document_review_from_the_home_attachment_and_import():
    at = run("documents", "inbox")
    page = text(at)
    assert r"What ForQen found in stmt\.csv" in page  # the file name is shown as plain text (markdown-escaped)
    assert at.selectbox[0].value.value == "bank_statement"
    assert any(m.label == "Records found" and m.value == "9" for m in at.metric)
    assert "Balances reconcile" in page
    import_button = next(b for b in at.button if b.label.startswith("Import 9 records"))
    assert import_button.disabled  # confirmation required first
    next(c for c in at.checkbox if c.label.startswith("I have reviewed these records")).check().run()
    next(b for b in at.button if b.label.startswith("Import 9 records")).click().run()
    assert not at.exception
    assert any(r"Imported 9 records from stmt\.csv" in s.value for s in at.success)  # escaped, shown as plain text


def test_imported_statement_reaches_transactions_and_insights():
    at = run("transactions", "statement")
    table = at.dataframe[0].value
    assert len(table) == 9 and set(table["Source"]) == {"stmt.csv"}
    assert "Classify bank movements" in html(at)
    insights_page = run("insights", "statement")
    assert "not classified yet" in html(insights_page)


def _home_sales(business_id: str, user_id: str, drop_sales_view: bool) -> None:
    from datetime import date

    from forqen.demo.loader import load_demo
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import home
    from forqen.frontend.state import get_services
    from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    owner = services.access.open_business(services.auth.sign_in("usr_demo_asha"), "biz_demo_kitchen")
    if services.sales.data_state(owner).is_empty:
        load_demo(services, owner, months=1)
    if drop_sales_view:
        ROLE_PERMISSIONS[Role.VIEWER] = ROLE_PERMISSIONS[Role.VIEWER] - {Permission.SALES_VIEW}
    try:
        ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
        home.render(services, ctx)
        import streamlit as st

        st.session_state["prompts"] = home.ordered_prompts(services, ctx)  # every question this person may ask
    finally:
        ROLE_PERMISSIONS[Role.VIEWER] = ROLE_PERMISSIONS[Role.VIEWER] | {Permission.SALES_VIEW}


@pytest.mark.parametrize(
    ("business", "user", "drop", "shown"),
    [
        ("biz_demo_kitchen", "usr_demo_asha", False, True),  # sales data, may view Sales
        ("biz_demo_kitchen", "usr_demo_meera", False, True),  # a Viewer still has SALES_VIEW
        ("biz_demo_kitchen", "usr_demo_meera", True, False),  # without SALES_VIEW: no Sales prompts
        ("biz_demo_newshop", "usr_demo_asha", False, False),  # no sales data: no Sales prompts
    ],
    ids=["owner-with-sales", "viewer-with-sales", "viewer-without-sales-view", "no-sales-data"],
)
@pytest.mark.slow
def test_sales_prompts_only_with_sales_data_and_permission(business, user, drop, shown):
    from forqen.frontend.pages.home import SALES_PROMPTS, SUGGESTED_PROMPTS

    at = AppTest.from_function(_home_sales, args=(business, user, drop), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    labels = at.session_state["prompts"]
    assert all(str(p) in labels for p in SUGGESTED_PROMPTS)  # the Finance prompts, with Finance access
    assert all((str(p) in labels) is shown for p in SALES_PROMPTS)


def _home_inventory(business_id: str, user_id: str, drop: str) -> None:
    from datetime import date

    from forqen.demo.loader import load_demo
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import home
    from forqen.frontend.state import get_services
    from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    owner = services.access.open_business(services.auth.sign_in("usr_demo_asha"), "biz_demo_kitchen")
    if services.inventory.data_state(owner).is_empty:
        load_demo(services, owner, months=1)
    removed = {Permission(drop)} if drop else set()
    ROLE_PERMISSIONS[Role.VIEWER] = ROLE_PERMISSIONS[Role.VIEWER] - removed
    try:
        ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
        home.render(services, ctx)
        import streamlit as st

        st.session_state["prompts"] = home.ordered_prompts(services, ctx)  # every question this person may ask
    finally:
        ROLE_PERMISSIONS[Role.VIEWER] = ROLE_PERMISSIONS[Role.VIEWER] | removed


@pytest.mark.parametrize(
    ("business", "user", "drop", "inventory", "loss"),
    [
        ("biz_demo_kitchen", "usr_demo_asha", "", True, True),  # inventory records, may view Inventory and Finance
        ("biz_demo_kitchen", "usr_demo_meera", "", True, True),  # a Viewer has INVENTORY_VIEW and FINANCE_VIEW
        ("biz_demo_kitchen", "usr_demo_meera", "inventory:view", False, False),  # without INVENTORY_VIEW: none
        ("biz_demo_kitchen", "usr_demo_meera", "finance:view", True, False),  # the loss question also needs Finance
        ("biz_demo_newshop", "usr_demo_asha", "", False, False),  # no inventory records: no Inventory prompts
    ],
    ids=["owner", "viewer", "viewer-without-inventory-view", "viewer-without-finance-view", "no-inventory-data"],
)
@pytest.mark.slow
def test_inventory_prompts_only_with_inventory_data_and_permission(business, user, drop, inventory, loss):
    from forqen.frontend.pages.home import INVENTORY_PROMPTS, STOCK_LOSS_PROMPT

    at = AppTest.from_function(_home_inventory, args=(business, user, drop), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    labels = at.session_state["prompts"]
    assert all((str(p) in labels) is inventory for p in INVENTORY_PROMPTS)
    assert (str(STOCK_LOSS_PROMPT) in labels) is loss


def _fallback_answer() -> None:
    from types import SimpleNamespace

    from forqen.assistant.core import AnswerMode, AssistantAnswer, ToolResult
    from forqen.config import AIProviderName
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages.assistant import render_answer as _render_answer

    apply_theme()
    answer = AssistantAnswer("How did I do?", "Revenue was steady.", AnswerMode.AI,
                             (ToolResult("finance.get_financial_summary", "Financial summary", "Last month"),),
                             provider_label="Google Gemini · spare-model", model="spare-model", main_model="main-model",
                             models_contacted=("main-model", "spare-model"))  # fmt: skip
    services = SimpleNamespace(ai=SimpleNamespace(external=True, name=AIProviderName.GEMINI))
    _render_answer(answer, services, shared_names=False)
    import streamlit as st

    from forqen.frontend.pages.assistant import info_icon, info_text

    st.html(info_icon(info_text(answer, services, False)))  # the (i) under the answer


def test_an_ai_answer_names_no_provider_and_no_model():
    """Phase 8.3: no chip and no footer; how the answer was written and what was sent sit in the (i) tooltip."""
    at = AppTest.from_function(_fallback_answer, default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    shown, captions = html(at), " ".join(c.value for c in at.caption)
    assert "AI written · checked against your records" in shown
    assert "Sent to our AI provider: your question and summarised figures (names hidden)" in shown
    for word in ("Google", "Gemini", "spare-model", "main-model"):
        assert word not in shown and word not in captions


def _rejected_answer() -> None:
    from types import SimpleNamespace

    from forqen.assistant.core import AnswerMode, AssistantAnswer, ToolResult
    from forqen.assistant.core.contracts import Fact
    from forqen.assistant.core.assistant import offline_text
    from forqen.config import AIProviderName
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages.assistant import render_answer as _render_answer

    apply_theme()
    results = (ToolResult("finance.get_financial_summary", "Financial summary", "Last month",
                          facts=(Fact("Revenue", "₹7,34,793", amount=73479300, unit="paise"),)),)  # fmt: skip
    reason = "the AI's answer contained a figure that could not be matched to your records (₹7.3 lakh), so it is not shown"
    answer = AssistantAnswer("How much revenue?", offline_text(results, reason, heading="The AI's answer could not be verified"),
                             AnswerMode.AI_REJECTED, results, ("₹7.3 lakh",), provider_label="Google Gemini · m",
                             error=reason, model="m", rejected_text="Revenue was about ₹7.3 lakh last month.")  # fmt: skip
    services = SimpleNamespace(ai=SimpleNamespace(external=True, name=AIProviderName.GEMINI))
    _render_answer(answer, services, shared_names=False)
    import streamlit as st

    from forqen.frontend.pages.assistant import info_icon, info_text, show_numbers

    st.html(info_icon(info_text(answer, services, False)))
    show_numbers(answer)  # as opened from "Show the numbers"


def test_a_rejected_ai_answer_is_not_shown_only_the_verified_figures_with_a_label():
    at = AppTest.from_function(_rejected_answer, default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert "The AI&#x27;s wording did not match your records" in html(at) or "The AI's wording did not match your records" in html(at)  # the one gentle line
    assert "Verified figures, the AI answer could not be checked" in html(at)  # in the (i)
    assert "AI written" not in html(at)
    main = " ".join(m.value for m in at.markdown)
    assert "Revenue: ₹7,34,793" in main and "Revenue was about" not in main  # the AI text is not in the answer
    details = at.expander[-1]
    assert details.label == "Rejected AI answer (not verified, not used)"
    assert at.code[0].value == "Revenue was about ₹7.3 lakh last month."  # only behind Show the numbers, marked as rejected
    assert "Sent to our AI provider" in html(at)  # the data did go to the AI (said in the (i))
