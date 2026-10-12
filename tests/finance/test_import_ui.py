"""The import review step in a real Streamlit runtime: edit, exclude, import, re-import.

AppTest cannot upload files, so the test loads the sample file the same way the uploader
step does and starts the wizard at step 3 (review).
"""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _review_step(file_name: str, fix_row_8: bool = False) -> None:
    from datetime import date

    import streamlit as st

    from forqen.config import PROJECT_ROOT
    from forqen.frontend.pages.finance import import_page
    from forqen.frontend.state import get_services
    from forqen.modules.finance.importer import (
        ParseOptions, build_staging, distinct_values, guess_mapping, guess_type_values, read_table, validate_rows,
    )  # fmt: skip

    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)  # fixed "today" for the sample's dates
    ctx = services.access.open_business(services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    wizard = st.session_state.setdefault("wizard", {"nonce": 0})
    if "review" not in wizard and not wizard.get("result"):
        path = PROJECT_ROOT / "samples" / file_name
        table = read_table(path.read_bytes(), path.name)
        mapping = guess_mapping(table.columns)
        mapping["type"] = mapping["type"] or "Dr/Cr"
        type_values = guess_type_values(distinct_values(table, mapping["type"]))
        staged = build_staging(table, mapping, type_values)
        first = validate_rows(staged, ParseOptions(today=date(2026, 10, 9)), services.finance.existing_records(ctx))
        includes = {c.row: c.include_by_default for c in first.checks}
        frame = import_page._review_frame(staged, includes)
        if fix_row_8:  # what a user does in the table: correct "twelve hundred" and tick the row
            frame.loc[frame["Row"] == 8, ["Amount (₹)", "Import"]] = ["1200", True]
        wizard.update(
            table=table,
            review={"signature": None, "frame": frame, "options": ParseOptions(), "version": 1},
        )
    if wizard.get("result"):
        st.success(wizard["result"])
    else:
        import_page._step_review(services, ctx, wizard, wizard["table"])
    st.metric("Saved revenue", services.finance.overview(ctx).totals.revenue_paise)
    st.metric("Saved transactions", services.finance.overview(ctx).totals.transaction_count)


def _metric(at, label):
    return next(m.value for m in at.metric if m.label == label)


def _import_button(at):
    return next(b for b in at.button if b.label.startswith("Import "))


def test_review_shows_counts_and_explains_problems():
    at = AppTest.from_function(_review_step, args=("sample_with_errors_SYNTHETIC.csv",), default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert _metric(at, "Ready") == "5"
    assert _metric(at, "Need fixing") == "7"
    assert _metric(at, "Possible duplicates") == "1"
    assert _metric(at, "Will be imported") == "5"
    problems = at.dataframe[-1].value
    assert "not a valid amount" in " ".join(problems["Details"])
    assert _import_button(at).label == "Import 5 transactions"


def test_corrected_row_is_imported_and_invalid_rows_are_not():
    at = AppTest.from_function(_review_step, args=("sample_with_errors_SYNTHETIC.csv", True), default_timeout=30)
    at.run()
    assert _metric(at, "Need fixing") == "6"
    assert _metric(at, "Will be imported") == "6"

    _import_button(at).click().run()
    assert not at.exception
    assert "Imported 6 transactions" in at.success[0].value
    assert _metric(at, "Saved transactions") == "6"
    # Income rows: 45,500 counter sales + 62,000 wholesale (first copy only) = ₹1,07,500
    assert _metric(at, "Saved revenue") == str(107_500_00)


def test_reimporting_the_same_file_adds_nothing():
    first = AppTest.from_function(_review_step, args=("forqen_sample_transactions_SYNTHETIC.csv",), default_timeout=30)
    first.run()
    assert _import_button(first).label == "Import 91 transactions"
    _import_button(first).click().run()
    revenue = _metric(first, "Saved revenue")

    again = AppTest.from_function(_review_step, args=("forqen_sample_transactions_SYNTHETIC.csv",), default_timeout=30)
    again.run()
    assert not again.exception
    assert _metric(again, "Already imported") == "91"
    assert _metric(again, "Will be imported") == "0"
    assert _import_button(again).disabled
    assert _metric(again, "Saved revenue") == revenue
