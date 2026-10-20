"""Adding a transaction by hand uses the import's checks, duplicate check, permissions and activity log."""

from datetime import date

import pytest

from forqen.errors import PermissionDeniedError, PossibleDuplicate, ValidationError

from .test_finance_ui import _run, isolated_app  # noqa: F401 - the page tests need its isolated app

ROW = {"date": date(2026, 10, 1), "type": "Expense", "amount": "1500.00", "category": "Rent", "description": "Shop rent",
       "counterparty": "Landlord"}  # fmt: skip


def test_a_transaction_added_by_hand_is_saved_and_logged(finance, owner_ctx):
    assert finance.add_transaction(owner_ctx, ROW).imported == 1
    [txn] = finance.transactions(owner_ctx)
    assert (txn.amount_paise, txn.category, txn.counterparty) == (150_000, "Rent", "Landlord")
    assert owner_ctx.audit_log().recent(1)[0].action == "finance.import"


def test_the_import_rules_apply(finance, owner_ctx):
    with pytest.raises(ValidationError, match="future"):
        finance.add_transaction(owner_ctx, {**ROW, "date": date(2027, 1, 1)})
    with pytest.raises(ValidationError, match="zero"):
        finance.add_transaction(owner_ctx, {**ROW, "amount": "0.00"})


def test_an_identical_transaction_needs_confirmation(finance, owner_ctx):
    finance.add_transaction(owner_ctx, ROW)
    with pytest.raises(PossibleDuplicate):
        finance.add_transaction(owner_ctx, ROW)
    assert finance.add_transaction(owner_ctx, ROW, save_anyway=True).imported == 1
    assert len(finance.transactions(owner_ctx)) == 2


def test_viewers_cannot_add(finance, viewer_ctx):
    with pytest.raises(PermissionDeniedError):
        finance.add_transaction(viewer_ctx, ROW)


def test_the_form_saves_and_shows_a_success_message():
    at = _run("transactions")
    at.number_input[0].set_value(2500.0)
    at.text_input[0].set_value("Electricity bill")
    next(b for b in at.button if b.label == "Save transaction").click().run()
    assert not at.error and not at.exception
    assert "Transaction saved" in " ".join(t.value for t in at.toast)
    assert len(at.dataframe[0].value) == 1


def test_the_form_is_hidden_from_viewers():
    at = _run("transactions", user="usr_demo_meera", business="biz_demo_kitchen")
    assert not [b for b in at.button if b.label == "Save transaction"]
