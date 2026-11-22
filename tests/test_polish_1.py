"""Polish pass 1: each page opens at the top, both samples, alert history, the sign in language picker, days not marked, deep links, the CA pack's Activity sheet."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT, Environment, Settings
from forqen.i18n import in_language, tr
from forqen.models.wording import quantity_noun
from forqen.modules.admin.payroll import day_ranges, unmarked_groups

APP = str(PROJECT_ROOT / "app.py")


@pytest.fixture
def normal_app(tmp_path, monkeypatch):
    """The app as it really runs: real accounts, no demo switcher."""
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "development")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_SEED_DEMO_DATA", "false")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "polish.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _services(tmp_path, name="polish"):
    from forqen.app_factory import build_services
    from forqen.models.business import BusinessProfileInput, BusinessType

    app = build_services(Settings(env=Environment.TEST, database_path=tmp_path / f"{name}.db", demo_mode=False))
    profile = BusinessProfileInput("Polish Shop", "IN", "INR", BusinessType.RETAIL, "Gujarat", "Surat")
    signed = app.accounts.sign_up(f"{name}@example.test", "Polish Owner", "a-long-unusual-phrase-77", business=profile)
    return app, app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


# ------------------------------------------------------------------ units


@pytest.mark.parametrize("quantity, unit, expected", [("1", "piece", "1 piece"), ("10", "piece", "10 pieces"), ("2", "box", "2 boxes"), ("6.2", "kg", "6.2 kg"), ("3", "dozen", "3 dozen"),
                                                      ("1", "roll", "1 roll"), ("-5", "piece", "-5 pieces"), ("4", "", "4")])  # fmt: skip
def test_units_agree_in_english(quantity, unit, expected):
    assert quantity_noun(quantity, unit) == expected


@pytest.mark.parametrize("language, expected", [("hi", "5 पीस"), ("gu", "5 પીસ")])
def test_units_in_the_language(language, expected):
    with in_language(language):
        assert quantity_noun("5", "piece") == expected


def test_a_unit_label_follows_the_language():
    from forqen.models.parties import Unit

    assert Unit.GRAM.label == "gram"
    with in_language("hi"):
        assert Unit.PIECE.label == "पीस"


# ------------------------------------------------------------------ days not marked


def test_days_become_ranges():
    days = [date(2026, 11, d) for d in (1, 2, 3, 4, 5, 8, 11, 12)]
    assert day_ranges(days) == "1–5, 8, 11–12"
    assert day_ranges([date(2026, 11, 3)]) == "3"
    assert day_ranges(reversed(days)) == "1–5, 8, 11–12"


def test_people_with_the_same_days_are_listed_together():
    month = [date(2026, 11, d) for d in range(1, 26)]
    unmarked = [(name, d) for name in ("A", "B", "C") for d in month] + [("D", date(2026, 11, 1))]
    groups = unmarked_groups(unmarked)
    assert groups == [(["A", "B", "C"], "1–25"), (["D"], "1")]
    assert len(unmarked) == 76 and len(groups) == 2  # 76 days read in two lines


# ------------------------------------------------------------------ both samples


def _sample_page(tmp: str) -> None:
    import pathlib

    import streamlit as st

    from forqen.app_factory import build_services
    from forqen.config import Environment, Settings
    from forqen.frontend.pages.sample_ui import explore_sample_button
    from forqen.models.business import BusinessProfileInput, BusinessType

    if "ctx" not in st.session_state:
        app = build_services(Settings(env=Environment.TEST, database_path=pathlib.Path(tmp) / "samples.db", demo_mode=False))
        profile = BusinessProfileInput("Food Shop", "IN", "INR", BusinessType.FOOD_AND_HOSPITALITY, "Gujarat", "Surat")
        signed = app.accounts.sign_up("samples@example.test", "Sample Owner", "a-long-unusual-phrase-77", business=profile)
        st.session_state["app"] = app
        st.session_state["ctx"] = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    explore_sample_button(st.session_state["app"], st.session_state["ctx"], key="t")


def test_both_samples_are_offered_the_closest_one_first(tmp_path):
    at = AppTest.from_function(_sample_page, args=(str(tmp_path),), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert [b.label for b in at.button] == ["Explore a sample business (Restaurant)", "Explore a sample business (Traders)"]


# ------------------------------------------------------------------ each page opens at the top


def _two_pages(first: str, second: str) -> None:
    import streamlit as st

    from forqen.frontend.pages import open_at_top

    st.session_state["first"] = open_at_top(first)
    st.session_state["second"] = open_at_top(second)
    st.session_state["again"] = open_at_top(second)


def test_only_moving_to_another_page_scrolls_to_the_top():
    at = AppTest.from_function(_two_pages, args=("a", "b"), default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert (at.session_state["first"], at.session_state["second"], at.session_state["again"]) == (False, True, False)


def test_the_scroll_reaches_the_boxes_streamlit_scrolls():
    from forqen.frontend.pages import _OPEN_AT_TOP

    assert "stMain" in _OPEN_AT_TOP and "stAppScrollToBottomContainer" in _OPEN_AT_TOP


def test_the_scroll_script_is_one_the_browser_accepts_and_runs_again_on_each_page():
    """A script-level const named after a window property (top) is a SyntaxError, so nothing ran: found in a real browser."""
    import re

    from forqen.frontend.pages import _OPEN_AT_TOP

    assert "(function ()" in _OPEN_AT_TOP
    assert not re.search(r"^(const|let) ", _OPEN_AT_TOP.removeprefix("<script>").strip(), re.M)
    assert "toTop" in _OPEN_AT_TOP and not re.search(r"(const|let)\s+top", _OPEN_AT_TOP)
    assert "{page}" in _OPEN_AT_TOP, "each page's frame must differ, or the browser keeps it and does not run the script"


# ------------------------------------------------------------------ English found inside Hindi and Gujarati screens


@pytest.mark.parametrize(("language", "finance"), [("hi", "फ़ाइनेंस"), ("gu", "ફાઇનાન્સ"), ("en", "Finance")])
def test_the_sidebar_headings_follow_the_language(language, finance):
    from forqen.i18n import in_language
    from forqen.modules.registry import list_modules

    with in_language(language):
        spec = next(m for m in list_modules() if m.key == "finance")
        assert spec.section_title == finance


@pytest.mark.parametrize(("language", "word"), [("hi", "दिन"), ("gu", "દિવસ"), ("en", "days")])
def test_metric_values_keep_their_figure_and_change_their_word(language, word):
    from forqen.i18n import in_language, tr

    with in_language(language):
        assert tr("finance.metrics.formatting.days", count="12.5") == f"12.5 {word}"


@pytest.mark.parametrize(("language", "word"), [("hi", "इनवॉइस"), ("gu", "ઇન્વોઇસ"), ("en", "invoices")])
def test_the_overdue_insight_title_has_no_stray_english(language, word):
    from forqen.i18n import in_language, tr

    with in_language(language):
        title = tr("finance.insights.invoices_overdue", count=10)
    assert title.startswith(f"10 {word}")
    assert (language == "en") == ("overdue" in title)


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_the_rejected_answer_notice_has_no_stray_english(language):
    from forqen.i18n import in_language, tr

    with in_language(language):
        text = tr("assistant.assistant.the_ai_s_answer_contained_that", value="a figure", unverified="₹1,75,881")
    assert "a figure" not in text and "₹1,75,881" in text


@pytest.mark.parametrize(("language", "short", "on"), [("hi", "कम", "चालू"), ("gu", "ઓછા", "ચાલુ"), ("en", "short", "on")])
def test_words_passed_into_a_sentence_are_translated_too(language, short, on):
    from forqen.i18n import in_language, tr

    with in_language(language):
        assert tr("finance.bills.short") == short
        assert tr("services.business_service.on") == on
        assert tr("services.business_service.ai_explanations", value=tr("services.business_service.on")).endswith(on)


def test_no_translation_keeps_a_placeholder_that_is_filled_with_english_words():
    """tr(key, value='s are' if n != 1 else ' is') is only safe when the Hindi and Gujarati text leaves {value} out."""
    import json
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "forqen"
    catalogs = {lang: json.loads((root / "i18n" / "catalogs" / f"{lang}.json").read_text(encoding="utf-8")) for lang in ("hi", "gu")}
    call = re.compile(r"""tr\(\s*["']([\w.]+)["']""")
    english = re.compile(r"""(\w+)=f?["'][^"']*[A-Za-z][^"']*["']\s+if""")
    problems = []
    for path in root.rglob("*.py"):
        if "i18n" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        for match in call.finditer(source):
            for arg in english.finditer(source[match.end():match.end() + 300].split(chr(10))[0]):
                problems += [f"{path.name}: {match[1]} ({lang}) {{{arg[1]}}}" for lang, catalog in catalogs.items()
                             if "{" + arg[1] in catalog.get(match[1], {}).get("text", "")]  # fmt: skip
    assert not problems, problems


# ------------------------------------------------------------------ alert history as records change


def test_the_rules_run_only_when_the_records_changed(monkeypatch):
    from forqen.frontend import pages

    stamp = [1]
    views = []
    services = SimpleNamespace(db=SimpleNamespace(change_stamp=lambda: stamp[0]), alerts=SimpleNamespace(view=lambda ctx: views.append(ctx)))
    ctx = SimpleNamespace(business=SimpleNamespace(id="b"))
    monkeypatch.setattr(pages.st, "session_state", {})
    pages.keep_alert_history(services, ctx)
    pages.keep_alert_history(services, ctx)
    assert views == []  # nothing changed
    stamp[0] = 2
    pages.keep_alert_history(services, ctx)
    pages.keep_alert_history(services, ctx)
    assert views == [ctx]
    pages.keep_alert_history(services, None)  # no business: nothing to do


def test_an_alert_cleared_on_another_page_is_in_the_history_at_once(tmp_path, monkeypatch):
    from forqen.frontend import pages
    from forqen.modules.admin.models import TaskDraft

    app, ctx = _services(tmp_path, "history")
    today = app.admin.today()
    task = app.admin.add_task(ctx, TaskDraft("Pay the rent", due_date=today - timedelta(days=3)))
    assert any(a.key.startswith("admin.overdue_tasks") for a in app.alerts.view(ctx).active)
    monkeypatch.setattr(pages.st, "session_state", {})
    pages.keep_alert_history(app, ctx)  # the page run that saw the alert
    app.admin.complete_task(ctx, task)
    pages.keep_alert_history(app, ctx)  # the next page run, whichever page it is
    assert any(h.key.startswith("admin.overdue_tasks") for h in app.alerts.history(ctx))


# ------------------------------------------------------------------ deep links and the sign in language


def test_every_page_of_the_app_has_an_address_without_a_session(demo_services, monkeypatch):
    from forqen.frontend import pages

    from forqen.frontend.pages import shell

    monkeypatch.setattr(pages.st, "Page", lambda run, title, icon="", url_path="", default=False: SimpleNamespace(url_path=url_path))
    monkeypatch.setattr(shell.st, "Page", lambda run, title, icon="", url_path="", default=False: SimpleNamespace(url_path=url_path))
    monkeypatch.setattr(shell, "register_pages", lambda found: None)
    principal = demo_services.auth.sign_in("usr_demo_asha")
    ctx = demo_services.access.open_business(principal, "biz_demo_traders")
    addresses = set(pages.build_navigation(demo_services, ctx, principal).pages)
    assert addresses - set(pages.known_page_paths()) - set(pages.PUBLIC_PATHS) == set()  # public pages open without a session anyway (8.3)


@pytest.mark.parametrize("header, expected", [("hi-IN,hi;q=0.9,en;q=0.8", "hi"), ("gu", "gu"), ("en-IN,en;q=0.9,hi;q=0.8", "en"), ("fr-FR,fr;q=0.9,hi;q=0.5", "hi"), ("fr-FR", "en"), ("", "en"), ("gu-IN;q=0.9", "gu")])
def test_the_browser_language_chooses_the_default(header, expected):
    from forqen.frontend.pages.account import browser_language

    assert browser_language(header) == expected


def test_the_sign_in_page_has_the_picker_and_a_choice_is_remembered(normal_app):
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    picker = at.get("button_group")[0]  # Welcome's language switch
    assert list(picker.proto.options[i].content for i in range(3)) == ["English", "हिन्दी", "ગુજરાતી"]
    picker.set_value("gu").run() if hasattr(picker, "set_value") else None
    at.session_state["fq_signed_out_language"] = "gu"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert tr("welcome.headline_1", lang="gu") in "\n".join(str(getattr(h, "proto", "")) for h in at.get("html")) + "\n".join(m.value for m in at.markdown)
    at.run()  # another page run: still Gujarati
    assert at.session_state["fq_signed_out_language"] == "gu"


def _deep(language: str, tmp: str) -> None:
    import pathlib

    import streamlit as st

    from forqen.app_factory import build_services
    from forqen.config import Environment, Settings
    from forqen.frontend.pages import account

    st.session_state["fq_signed_out_language"] = language
    account.render_sign_in(build_services(Settings(env=Environment.TEST, database_path=pathlib.Path(tmp) / "d.db", demo_mode=False)), deep_link=True)


@pytest.mark.parametrize("language", ["en", "hi", "gu"])
def test_a_deep_link_says_to_sign_in_in_the_language(language, tmp_path):
    at = AppTest.from_function(_deep, args=(language, str(tmp_path)), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert [i.value for i in at.info] == [tr("account.sign_in_to_open_that_page", lang=language)]


# ------------------------------------------------------------------ the CA pack's Activity sheet


def test_the_activity_sheet_lists_changes_and_marks_those_after_the_period(tmp_path):
    from io import BytesIO

    from openpyxl import load_workbook

    from forqen.modules.finance.ca_pack import ActivityRow, FIGURE_ACTIONS, PeriodKind, period_containing
    from forqen.modules.finance.ca_pack_files import workbook_bytes

    app, ctx = _services(tmp_path, "activity")
    today = app.finance.today()
    ctx.audit_log().record("finance.invoice_deleted", user_id=ctx.principal.user.id, details="Deleted invoice INV-9.")
    ctx.audit_log().record("admin.task_created", user_id=ctx.principal.user.id, details="Not about figures.")
    previous = period_containing(PeriodKind.MONTH, today.replace(day=1) - timedelta(days=1))
    pack = app.ca_pack.build(ctx, previous)
    assert [r for r in pack.activity if r.change == FIGURE_ACTIONS["finance.invoice_deleted"]] == [ActivityRow(today.isoformat(), "Polish Owner", "Invoice deleted", "Deleted invoice INV-9.", True)]
    assert not any("Not about figures" in r.details for r in pack.activity)
    sheet = load_workbook(BytesIO(workbook_bytes(pack)))["Activity"]
    rows = list(sheet.iter_rows(values_only=True))
    assert any(row[3] == "Deleted invoice INV-9." and row[4] == "Yes" for row in rows)


def test_counter_sales_are_a_section_of_their_own_not_a_list_of_unlinked_money(tmp_path):
    """The backlog's question about restaurants: everyday takings are one line per day, never in "Money in not linked to an invoice"."""
    from forqen.modules.finance.ca_pack import CHECK_SECTIONS

    assert "Everyday sales not invoiced" in CHECK_SECTIONS and "Money in not linked to an invoice" in CHECK_SECTIONS


def test_styles_for_the_small_fixes():
    from forqen.frontend.design.theme import stylesheet

    css = stylesheet()
    assert "container-type: inline-size" in css and "cqi" in css  # a KPI figure follows its card
    assert "st-key-fq_new_chat" in css and 'st-key-fq_alerts_actions' in css  # no wrapping on these buttons


def test_the_picker_amount_follows_the_table():
    from forqen.models.money import format_money, money_view

    with money_view([5310_00, 1200_00]):
        assert format_money(5310_00) == "₹5,310"
    with money_view([5310_50, 1200_00]):
        assert format_money(5310_50) == "₹5,310.50"


def test_a_language_from_the_address_stays_when_moving_to_log_in(normal_app):
    """Welcome opened with ?lang=gu, then Log in: still Gujarati (moving pages drops the address's ?lang)."""
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["lang"] = "gu"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["fq_signed_out_language"] == "gu"
    at.query_params.clear()
    at._page_hash = next(h for h, info in at._registered_pages.items() if info.get("url_pathname") == "login")
    at.run()
    shown = "\n".join(str(getattr(h, "proto", "")) for h in at.get("html"))
    assert tr("login.headline_1", lang="gu") in shown
