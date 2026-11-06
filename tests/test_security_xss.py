"""Cross-site scripting: user-entered and imported text is shown as plain text on every page.

One payload (a script tag, an image with an onerror handler, and a markdown image pointing at another host) is planted
in every kind of text a user or a file can supply: the user's name, the business name, customer, supplier, staff and
product names, task and reminder titles and notes, invoice numbers, an imported file's name and its values, and an AI
answer. Every page is then opened, and every element that Streamlit renders as HTML or markdown is checked.

The companion tests prove the check itself fails when escaping is missing.
"""

from __future__ import annotations

import re
from datetime import timedelta

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.ai.providers import AIProvider, AIReply
from forqen.config import PROJECT_ROOT, AIProviderName
from forqen.models.business import BusinessProfileInput, BusinessType

APP = str(PROJECT_ROOT / "app.py")
PASSWORD = "harbour-lantern-42"
PAYLOAD = "<script>x()</script><img src=x onerror=y()>![i](http://evil.test/i.png)"

RAW_HTML = re.compile(r"(?<!\\)<(script|img src=x)", re.IGNORECASE)  # an unescaped tag (escaped: &lt; or \<)
MARKDOWN_IMAGE = "![i]("  # an unescaped markdown image (escaped: \!\[i\]\( or !\[i]\()


def walk(node):
    yield node
    for child in (getattr(node, "children", None) or {}).values():
        yield from walk(child)


def payload_shown(at: AppTest) -> int:
    """How many rendered texts (HTML, markdown, labels) contain the payload, escaped or not ("evil" survives escaping)."""
    return sum(1 for node in walk(at._tree) if getattr(node, "proto", None) is not None and node.type != "code"
               for d in node.proto.DESCRIPTOR.fields if d.name in ("body", "label", "help")
               and isinstance(getattr(node.proto, d.name), str) and "evil" in getattr(node.proto, d.name))  # fmt: skip


def violations(at: AppTest) -> list[str]:
    """Every rendered element where the payload would run or load: raw tags in HTML, or tags and images in markdown
    (captions, alerts, toasts, widget labels and help, expander labels). Tables and code blocks show text literally."""
    found = []
    for node in walk(at._tree):
        proto = getattr(node, "proto", None)
        if proto is None or node.type in ("code", "dataframe", "arrow_data_frame", "table", "vega_lite_chart", "arrow_vega_lite_chart"):
            continue
        names = {d.name for d in proto.DESCRIPTOR.fields}
        for field in ("body", "label", "help"):
            if field not in names:
                continue
            value = getattr(proto, field)
            if not isinstance(value, str) or "x()" not in value and "evil.test" not in value:
                continue
            if RAW_HTML.search(value) or (node.type != "html" and MARKDOWN_IMAGE in value):
                found.append(f"{node.type}.{field}: {value[:160]!r}")
    return found


# ---------------------------------------------------------------------------------------------------- the check itself


def _unescaped():
    import streamlit as st

    payload = "<script>x()</script><img src=x onerror=y()>![i](http://evil.test/i.png)"
    st.html(f"<p>{payload}</p>")
    st.markdown(f"**{payload}**")
    st.caption(payload)
    st.text_input(payload)


def _escaped():
    from html import escape

    import streamlit as st

    from forqen.frontend.design.formatting import md, md_html, safe_markdown

    payload = "<script>x()</script><img src=x onerror=y()>![i](http://evil.test/i.png)"
    st.html(f"<p>{escape(payload)}</p>")
    st.markdown(f"**{md(payload)}**")
    st.markdown(f"**{md_html(payload)}**", unsafe_allow_html=True)
    st.markdown(safe_markdown(f"Answer about {payload}"))
    st.caption(md(payload))
    st.text_input(md(payload))


def test_the_check_finds_text_that_is_not_escaped():
    found = violations(AppTest.from_function(_unescaped).run())
    assert {f.split(":")[0] for f in found} == {"html.body", "markdown.body", "caption.body", "text_input.label"}


def test_the_check_passes_text_that_is_escaped():
    assert violations(AppTest.from_function(_escaped).run()) == []


# ---------------------------------------------------------------------------------------------------- every page


class PayloadProvider(AIProvider):
    """An AI that answers with the payload (a general answer, no business data)."""

    name = AIProviderName.GEMINI
    model = "test-model"

    def chat(self, messages, *, system="", tools=(), json_mode=False):
        return AIReply(text=f"Here you go: {PAYLOAD}")


@pytest.fixture
def planted(tmp_path, monkeypatch):
    """A signed-up business whose every kind of text holds the payload."""
    from forqen.frontend.state import get_services
    from forqen.modules.admin.models import ReminderDraft, StaffDraft, TaskDraft
    from forqen.modules.finance import importer as fin
    from forqen.modules.finance.models import InvoiceDraft
    from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows
    from forqen.modules.sales import importer as sal

    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "xss.db"))
    st.cache_resource.clear()
    s = get_services()
    s.assistant.provider = PayloadProvider()
    business = BusinessProfileInput(PAYLOAD[:60], "IN", "INR", BusinessType.RETAIL, city="x()")
    signed = s.accounts.sign_up("ravi@example.com", PAYLOAD[:80], PASSWORD, business=business)
    principal = signed.principal
    ctx = s.access.open_business(principal, s.access.accessible_businesses(principal)[0][0].id)
    s.businesses.complete_setup(ctx, business, ai_enabled=True, fy_start_month=4)
    ctx = s.access.open_business(principal, ctx.business.id)
    today = s.finance.today()
    day = (today - timedelta(days=5)).strftime("%d/%m/%Y")

    csv = f"Date,Description,Type,Amount,Customer or supplier\n{day},{PAYLOAD},Income,1000,{PAYLOAD}\n"
    table = fin.read_table(csv.encode(), f"{PAYLOAD[:30]}.csv")
    report = fin.validate_rows(fin.build_staging(table, fin.guess_mapping(table.columns)), fin.ParseOptions(today=today))
    s.finance.import_transactions(ctx, fin.build_plan(report, {c.row for c in report.checks}, source_name=f"{PAYLOAD[:40]}.csv"))
    s.finance.create_invoice(ctx, InvoiceDraft(PAYLOAD[:40], PAYLOAD[:80], today - timedelta(days=3), today + timedelta(days=10), 50_000))

    sales_csv = (f"Order reference,Order date,Customer,Product,Quantity,Unit,Unit price,Line total\n"
                 f"{PAYLOAD[:30]},{day},{PAYLOAD},{PAYLOAD},2,piece,10,20\n")  # fmt: skip
    table = sal.read_table(sales_csv.encode(), f"{PAYLOAD[:30]}.csv")
    report = sal.validate_sales_rows(sal.build_staging(table, sal.guess_mapping(table.columns, sal.Shape.LINES)),
                                     sal.SalesParseOptions(sal.Shape.LINES, today=today))  # fmt: skip
    s.sales.import_orders(ctx, sal.build_plan(report), source_name=f"{PAYLOAD[:40]}.csv", shape="lines", rows_in_file=1,
                          confirmed_new=True)  # fmt: skip

    rows = [{"row": 2, "reference": "PB-1", "date": day, "supplier": PAYLOAD, "product": PAYLOAD + " stock", "quantity": "5",
             "unit_cost": "10", "line_total": None, "unit": "piece"}]  # fmt: skip
    report = validate_purchase_rows(rows, InventoryParseOptions(today=today), known_products=s.inventory.known_products(ctx))
    s.inventory.import_purchases(ctx, report, source_name=f"{PAYLOAD[:40]}.csv", confirmed=True)

    staff = s.admin.add_staff(ctx, StaffDraft(PAYLOAD[:80], PAYLOAD[:60]))
    s.admin.add_task(ctx, TaskDraft(PAYLOAD, notes=PAYLOAD, assignee_staff_id=staff, due_date=today))
    s.admin.add_reminder(ctx, ReminderDraft(PAYLOAD, today, notes=PAYLOAD))
    yield signed.token
    st.cache_resource.clear()


def test_planted_text_renders_as_plain_text_on_every_page(planted):
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["fq_session_token"] = planted
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    pages = {info.get("url_pathname"): h for h, info in at._registered_pages.items()}
    assert len(pages) >= 24
    problems, shown = {}, {}
    for url_path, page_hash in pages.items():
        at._page_hash = page_hash
        at.run()
        assert not at.exception, (url_path, [e.value for e in at.exception])
        problems.update({f"{url_path or 'home'} · {v}": 1 for v in violations(at)})
        shown[url_path] = payload_shown(at)
    # the payload really is on screen, on the pages that show each kind of text
    assert sum(shown.values()) >= 40 and all(shown[p] for p in ("", "admin-tasks", "admin-reminders", "finance-transactions",
                                                                "finance-invoices", "inventory-purchases", "settings")), shown
    # an AI answer and a template answer that quote the planted names, on the Assistant page
    at._page_hash = pages["assistant"]
    at.run()
    for question in ("Tell me something nice", "Who are my top customers?", "What tasks are due today?"):
        at.chat_input[0].set_value(question).run()
        assert not at.exception, [e.value for e in at.exception]
    assert any("evil" in m.value for m in at.markdown)  # the answers really quote the payload
    problems.update({f"assistant · {v}": 1 for v in violations(at)})
    assert list(problems) == []
