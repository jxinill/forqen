"""Finance template answers: common Finance questions answered by Forqen from fixed tool calls, without AI.

Each intent names the tools it needs and writes plain sentences that insert figures only exactly as the tools display
them. The assistant core matches questions to these intents conservatively and still runs the grounding check on
every answer written here (forqen/assistant/core/templates.py).
"""

from __future__ import annotations

from forqen.i18n import tr

from forqen.assistant.core.contracts import Intent, PeriodUse, TemplateInput, ToolResult

SUMMARY = "finance.get_financial_summary"
COMPARE = "finance.compare_periods"
EXPENSES = "finance.get_expense_breakdown"
REVENUE = "finance.get_revenue_breakdown"
TREND = "finance.get_monthly_trend"
RECEIVABLES = "finance.get_receivables"
UNUSUAL = "finance.find_unusual_transactions"
COVERAGE = "finance.get_data_coverage"
CASH = "finance.get_cash_position"
FOLLOWUPS = "finance.get_followup_list"
BEHAVIOUR = "finance.get_payment_behaviour"
PAYABLES = "finance.get_payables"
FORECAST = "finance.get_cash_forecast"
INVOICED = "finance.get_invoices_issued"
QUOTES = "finance.get_open_quotations"
CA_PACK = "finance.get_ca_pack_link"
BILLS_DUE = "finance.get_bills_due"
MY = r"(?:my |our |the )?"
LIST = 5


def _empty(inp: TemplateInput, *tools: str) -> str | None:
    """An honest answer when a tool found no records for the period, else None."""
    for tool in tools:
        result = inp.result(tool)
        if not result.facts and not result.rows:
            reason = next((m for m in result.missing if "DEMO DATA" not in m), "")
            if not reason or reason.startswith("No transactions"):
                return tr("finance.assistant_templates.your_records_have_no_transactions_so", when=inp.when)
            return tr("finance.assistant_templates.there_is_nothing_to_show_yet", when=inp.when, reason=_sentence(reason))
    return None


def _sentence(text: str) -> str:
    return text if text.endswith(".") else text + "."


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _demo_note(*results: ToolResult) -> str:
    return tr("finance.assistant_templates.these_records_include_demo_data_not") if any(
        any("DEMO DATA" in m for m in r.missing) or any("DEMO DATA" in f.value for f in r.facts) for r in results) else ""


def _profit_sentence(inp: TemplateInput) -> str:
    profit, loss = inp.value(SUMMARY, tr("finance.assistant_templates.net_profit")), inp.value(SUMMARY, tr("finance.assistant_templates.net_loss"))
    margin = inp.value(SUMMARY, tr("finance.assistant_templates.profit_margin"))
    margin_text = tr("finance.assistant_templates.a_profit_margin_of", margin=margin) if margin and margin != "not available" else ""
    if profit is not None:
        return tr("finance.assistant_templates.you_made_a_net_profit_of", profit=profit, margin_text=margin_text)
    return tr("finance.assistant_templates.you_made_a_net_loss_your", loss=loss, margin_text=margin_text)


def _excluded(inp: TemplateInput) -> str:
    items = [f"{f.label.removeprefix('Not counted in profit: ').lower()} {f.value}" for f in inp.result(SUMMARY).facts
             if f.label.startswith("Not counted in profit: ")]  # fmt: skip
    return tr("finance.assistant_templates.some_money_movements_are_not_counted", items=_join(items)) if items else ""


# ------------------------------------------------------------------ the answers


def performance(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY):
        return empty
    revenue, expenses = inp.value(SUMMARY, tr("finance.assistant_templates.revenue")), inp.value(SUMMARY, tr("finance.assistant_templates.expenses"))
    count = inp.value(SUMMARY, tr("finance.assistant_templates.transactions"))
    return (tr("finance.assistant_templates.your_revenue_was_and_your_expenses", when=inp.when, revenue=revenue, expenses=expenses, inp=_profit_sentence(inp), count=count, inp2=_excluded(inp), SUMMARY=_demo_note(inp.result(SUMMARY))))


def profit(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY):
        return empty
    revenue, expenses = inp.value(SUMMARY, tr("finance.assistant_templates.revenue")), inp.value(SUMMARY, tr("finance.assistant_templates.expenses"))
    return (tr("finance.assistant_templates.revenue_of_less_expenses_of", when=inp.when, inp=_profit_sentence(inp), revenue=revenue, expenses=expenses, inp2=_excluded(inp), SUMMARY=_demo_note(inp.result(SUMMARY))))


def revenue_and_expenses(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY, REVENUE, EXPENSES):
        return empty
    revenue, expenses = inp.value(SUMMARY, tr("finance.assistant_templates.revenue")), inp.value(SUMMARY, tr("finance.assistant_templates.expenses"))
    sources = [f"{r['category']} ({r['revenue']})" for r in inp.result(REVENUE).rows if "category" in r][:3]
    costs = [f"{r['category']} ({r['amount']}, {r['share']})" for r in inp.result(EXPENSES).rows][:3]
    lines = [tr("finance.assistant_templates.your_revenue_was_and_your_expenses_2", when=inp.when, revenue=revenue, expenses=expenses, inp=_profit_sentence(inp))]
    if sources:
        lines.append(tr("finance.assistant_templates.most_of_your_revenue_came_from", sources=_join(sources)))
    if costs:
        lines.append(tr("finance.assistant_templates.your_largest_expenses_were", costs=_join(costs)))
    return " ".join(lines) + _excluded(inp) + _demo_note(inp.result(SUMMARY))


def top_expenses(inp: TemplateInput) -> str:
    if empty := _empty(inp, EXPENSES):
        return empty
    rows = inp.result(EXPENSES).rows
    lines = [tr("finance.assistant_templates.your_expenses_came_to_the_biggest", when=inp.when, EXPENSES=inp.value(EXPENSES, tr("finance.assistant_templates.total_expenses")))]
    lines += [tr("finance.assistant_templates.of_expenses", r=r['category'], r2=r['amount'], r3=r['share']) for r in rows[:LIST]]
    if len(rows) > LIST:
        lines.append(tr("finance.assistant_templates.and_smaller_categor", value=len(rows) - LIST, value2='y' if len(rows) - LIST == 1 else 'ies'))
    return "\n".join(lines)


def expense_increase(inp: TemplateInput) -> str:
    """Says how expenses changed and which categories rose the most. Never claims to know why."""
    if empty := _empty(inp, COMPARE):
        return empty
    result = inp.result(COMPARE)
    latest, before = [f for f in result.facts if f.label.startswith("Expenses ") and f.label != "Expenses change"][:2]
    change = result.fact(tr("finance.assistant_templates.expenses_change"))
    before_label = before.label.removeprefix("Expenses ")
    latest_key = latest.label.removeprefix("Expenses ")
    # only categories that really rose: the compare tool writes an unchanged category as "+₹0 (+0.0%)"
    risen = [r for r in result.rows if str(r.get("change", "")).startswith("+") and r[latest_key] != r[before_label]][:3]
    if change.amount > 0:
        lines = [tr("finance.assistant_templates.your_expenses_went_up_you_spent", when=inp.when, value=latest.value, value2=before.value, before_label=before_label, value3=change.value)]  # fmt: skip
        if risen:
            lines.append(tr("finance.assistant_templates.these_categories_went_up_the_most") if len(risen) > 1 else tr("finance.assistant_templates.this_category_went_up_the_most"))
    else:
        lines = [tr("finance.assistant_templates.your_expenses_did_not_go_up", when=inp.when, value=latest.value, value2=before.value, before_label=before_label, value3=change.value)]  # fmt: skip
        if risen:
            lines.append(tr("finance.assistant_templates.a_few_categories_still_went_up") if len(risen) > 1 else tr("finance.assistant_templates.one_category_still_went_up"))
    lines += [tr("finance.assistant_templates.from_to_a_change_of", r=r['category'], r2=r[before_label], r3=r[latest_key], r4=r['change']) for r in risen]
    lines.append(tr("finance.assistant_templates.these_are_the_categories_that_changed"))  # fmt: skip
    return "\n".join(lines)


def receivables(inp: TemplateInput) -> str:
    if empty := _empty(inp, RECEIVABLES):
        return empty
    open_count, overdue_count = inp.amount(RECEIVABLES, tr("finance.assistant_templates.open_invoices")), inp.amount(RECEIVABLES, tr("finance.assistant_templates.overdue_invoices"))
    if not open_count:
        return tr("finance.assistant_templates.no_customer_owes_you_money_all", when=inp.when)
    opening = (tr("finance.assistant_templates.customers_owe_you_on_open_invoice", when=inp.when, RECEIVABLES=inp.value(RECEIVABLES, tr("finance.assistant_templates.outstanding")), RECEIVABLES2=inp.value(RECEIVABLES, tr("finance.assistant_templates.open_invoices")), value='s' if open_count != 1 else ''))  # fmt: skip
    if not overdue_count:
        return tr("finance.assistant_templates.none_of_them_is_overdue_yet", opening=opening)
    lines = [tr("finance.assistant_templates.of_them_past_the_due_date", opening=opening, RECEIVABLES=inp.value(RECEIVABLES, tr("finance.assistant_templates.overdue_invoices")), value='are' if overdue_count != 1 else 'is', RECEIVABLES2=inp.value(RECEIVABLES, tr("finance.assistant_templates.overdue")))]  # fmt: skip
    overdue = [r for r in inp.result(RECEIVABLES).rows if r.get("days_overdue")]
    lines += [tr("finance.assistant_templates.from_still_due_days_overdue", r=r['invoice'], r2=r['customer'], r3=r['outstanding'], r4=r['days_overdue'])
              for r in overdue[:LIST]]  # fmt: skip
    return "\n".join(lines)


def _no_invoices(inp: TemplateInput, tool: str) -> str | None:
    if not inp.result(tool).facts:
        return tr("finance.assistant_templates.there_are_no_invoices_in_forqen", when=inp.when)
    return None


def _overdue_rows(inp: TemplateInput) -> list[dict]:
    return [r for r in inp.result(FOLLOWUPS).rows if r.get("list") == "overdue"]


def call_today(inp: TemplateInput) -> str:
    if empty := _no_invoices(inp, FOLLOWUPS):
        return empty
    rows = _overdue_rows(inp)
    if not rows:
        return tr("finance.assistant_templates.no_customer_has_an_overdue_invoice", when=inp.when)
    lines = [tr("finance.assistant_templates.customer_overdue_invoices_together_call_them", when=inp.when, FOLLOWUPS=inp.value(FOLLOWUPS, tr("finance.assistant_templates.customers_overdue")), value='s have' if len(rows) != 1 else ' has', FOLLOWUPS2=inp.value(FOLLOWUPS, tr("finance.assistant_templates.overdue")))]  # fmt: skip
    for r in rows[:LIST]:
        line = tr("finance.assistant_templates.overdue_invoice_is_days_overdue", r=r['customer'], r2=r['overdue'], r3=r['oldest_invoice'], r4=r['days_overdue'])
        if r["promise_passed"] == "yes":
            line += tr("finance.assistant_templates.they_promised_to_pay_by_which", r=r['promised_date'])
        elif r["promised_date"] != "none":
            line += tr("finance.assistant_templates.they_promised_to_pay_by", r=r['promised_date'])
        lines.append(line)
    return "\n".join(lines)


def owes_most(inp: TemplateInput) -> str:
    if empty := _no_invoices(inp, FOLLOWUPS):
        return empty
    rows = sorted(_overdue_rows(inp), key=lambda r: r["owed_rank"])
    if not rows:
        return tr("finance.assistant_templates.no_customer_has_an_overdue_invoice_2", when=inp.when)
    lines = [tr("finance.assistant_templates.among_customers_with_overdue_invoices_these", when=inp.when)]
    lines += [tr("finance.assistant_templates.owed_of_which_is_overdue", r=r['customer'], r2=r['owed'], r3=r['overdue']) for r in rows[:LIST]]
    return "\n".join(lines)


def pays_late(inp: TemplateInput) -> str:
    result = inp.result(BEHAVIOUR)
    if not result.facts:
        return tr("finance.assistant_templates.there_are_no_invoices_in_forqen_2", when=inp.when)
    rows = [r for r in result.rows if r["average_days_late"] != "not enough history"]
    if not rows:
        return (tr("finance.assistant_templates.no_customer_has_at_least_3", when=inp.when))  # fmt: skip
    late = [r for r in rows if r["average_days_late"] not in ("0", "0.0")]
    if not late:
        return tr("finance.assistant_templates.every_customer_with_enough_history_at", when=inp.when)
    lines = [tr("finance.assistant_templates.based_on_their_past_invoices_customers", when=inp.when)]
    lines += [tr("finance.assistant_templates.on_average_days_late_of_invoices", r=r['customer'], r2=r['average_days_late'], r3=r['paid_on_time'])
              for r in late[:LIST]]  # fmt: skip
    return "\n".join(lines)


def promises(inp: TemplateInput) -> str:
    rows = [r for r in inp.result(FOLLOWUPS).rows if r.get("list") == "promise"]
    if not rows:
        return tr("finance.assistant_templates.no_customer_has_a_promised_payment", when=inp.when)
    lines = [tr("finance.assistant_templates.customer_promised_to_pay", when=inp.when, rows=len(rows), value='s' if len(rows) != 1 else '')]
    lines += [tr("finance.assistant_templates.by_still_owes", r=r['customer'], r2=r['promised_date'], r3=r['still_owed']) for r in rows[:LIST]]
    return "\n".join(lines)


def _no_bills(inp: TemplateInput, tool: str) -> str | None:
    if not inp.result(tool).facts:
        return tr("finance.assistant_templates.there_are_no_supplier_bills_in", when=inp.when)
    return None


def what_i_owe(inp: TemplateInput) -> str:
    if empty := _no_bills(inp, PAYABLES):
        return empty
    suppliers = [r for r in inp.result(PAYABLES).rows if r.get("list") == "supplier"]
    if not suppliers:
        return tr("finance.assistant_templates.you_owe_your_suppliers_nothing_no", when=inp.when)
    open_bills = inp.amount(PAYABLES, tr("finance.assistant_templates.open_bills"))
    lines = [tr("finance.assistant_templates.you_owe_suppliers_on_open_bill", when=inp.when, PAYABLES=inp.value(PAYABLES, tr("finance.assistant_templates.you_owe")), PAYABLES2=inp.value(PAYABLES, tr("finance.assistant_templates.open_bills")), value='s' if open_bills != 1 else '')
             + (tr("finance.assistant_templates.of_which_is_overdue", PAYABLES=inp.value(PAYABLES, tr("finance.assistant_templates.overdue"))) if inp.amount(PAYABLES, tr("finance.assistant_templates.overdue")) else tr("finance.assistant_templates.none_of_it_overdue"))
             + tr("finance.assistant_templates.by_supplier_oldest_due_first")]  # fmt: skip
    for r in suppliers[:LIST]:
        lines.append(tr("finance.assistant_templates.owed", r=r['supplier'], r2=r['owed']) + (tr("finance.assistant_templates.overdue_2", r=r['overdue']) if r["overdue"] not in ("₹0", "₹0.00") else "")
                     + tr("finance.assistant_templates.oldest_due", r=r['oldest_due']))  # fmt: skip
    return "\n".join(lines)


def bills_due(inp: TemplateInput) -> str:
    if empty := _no_bills(inp, BILLS_DUE):
        return empty
    rows = inp.result(BILLS_DUE).rows
    if not rows:
        return tr("finance.assistant_templates.no_supplier_bill_is_due", when=inp.when)
    lines = [tr("finance.assistant_templates.supplier_bill_due_together", when=inp.when, BILLS_DUE=inp.value(BILLS_DUE, tr("finance.assistant_templates.bills_due")), value='s are' if len(rows) != 1 else ' is', BILLS_DUE2=inp.value(BILLS_DUE, tr("finance.assistant_templates.amount_due")))]  # fmt: skip
    lines += [tr("finance.assistant_templates.bill_due_on", r=r['supplier'], r2=r['bill'], r3=r['outstanding'], r4=r['due']) + (tr("finance.assistant_templates.already_overdue") if r["status"] == "Overdue" else "")
              for r in rows[:LIST]]  # fmt: skip
    return "\n".join(lines)


def overdue_bills(inp: TemplateInput) -> str:
    if empty := _no_bills(inp, PAYABLES):
        return empty
    rows = [r for r in inp.result(PAYABLES).rows if r.get("list") == "overdue"]
    if not rows:
        return tr("finance.assistant_templates.no_supplier_bill_is_overdue", when=inp.when)
    lines = [tr("finance.assistant_templates.supplier_bill_overdue_together_the_longest", when=inp.when, PAYABLES=inp.value(PAYABLES, tr("finance.assistant_templates.overdue_bills")), value='s are' if len(rows) != 1 else ' is', PAYABLES2=inp.value(PAYABLES, tr("finance.assistant_templates.overdue")))]  # fmt: skip
    lines += [tr("finance.assistant_templates.bill_still_due_days_overdue", r=r['supplier'], r2=r['bill'], r3=r['outstanding'], r4=r['days_overdue']) for r in rows[:LIST]]
    return "\n".join(lines)


def _forecast_missing(inp: TemplateInput) -> str | None:
    result = inp.result(FORECAST)
    if not result.facts:
        return tr("finance.assistant_templates.there_is_no_cash_forecast_yet", when=inp.when, value=_sentence(result.missing[0]) if result.missing else tr("finance.assistant_templates.add_your_current_balance"))
    return None


def _forecast_tail(inp: TemplateInput) -> str:
    return (tr("finance.assistant_templates.overdue_invoices_not_counted_no_promised", FORECAST=inp.value(FORECAST, tr("finance.assistant_templates.overdue_invoices_not_counted"))))


def run_short(inp: TemplateInput) -> str:
    if missing := _forecast_missing(inp):
        return missing
    below = inp.amount(FORECAST, tr("finance.assistant_templates.days_below_zero"))
    lowest = f"{inp.value(FORECAST, tr("finance.assistant_templates.lowest_projected_balance"))} on {inp.value(FORECAST, tr("finance.assistant_templates.lowest_on"))}"
    if below:
        text = (tr("finance.assistant_templates.your_balance_is_projected_to_go", when=inp.when, FORECAST=inp.value(FORECAST, tr("finance.assistant_templates.days_below_zero")), value='s' if below != 1 else '', FORECAST2=inp.value(FORECAST, tr("finance.assistant_templates.first_day_below_zero")), lowest=lowest))  # fmt: skip
    else:
        text = tr("finance.assistant_templates.your_balance_is_not_projected_to", when=inp.when, lowest=lowest)
    if inp.amount(FORECAST, tr("finance.assistant_templates.days_below_the_safety_buffer")):
        days = inp.amount(FORECAST, tr("finance.assistant_templates.days_below_the_safety_buffer"))
        text += tr("finance.assistant_templates.it_is_below_your_safety_buffer", FORECAST=inp.value(FORECAST, tr("finance.assistant_templates.days_below_the_safety_buffer")), value='s' if days != 1 else '')
    return text + _forecast_tail(inp)


def lowest_balance(inp: TemplateInput) -> str:
    if missing := _forecast_missing(inp):
        return missing
    return (tr("finance.assistant_templates.the_lowest_projected_balance_in_the", when=inp.when, FORECAST=inp.value(FORECAST, tr("finance.assistant_templates.lowest_projected_balance")), FORECAST2=inp.value(FORECAST, tr("finance.assistant_templates.lowest_on")), FORECAST3=inp.value(FORECAST, tr("finance.assistant_templates.starting_balance")), FORECAST4=inp.value(FORECAST, tr("finance.assistant_templates.starting_balance_date")))) + _forecast_tail(inp)  # fmt: skip


def cash_in_30_days(inp: TemplateInput) -> str:
    if missing := _forecast_missing(inp):
        return missing
    return (tr("finance.assistant_templates.your_projected_bank_and_cash_balance", when=inp.when, FORECAST=inp.value(FORECAST, tr("finance.assistant_templates.end_date")), FORECAST2=inp.value(FORECAST, tr("finance.assistant_templates.projected_balance_at_the_end")), FORECAST3=inp.value(FORECAST, tr("finance.assistant_templates.starting_balance")), FORECAST4=inp.value(FORECAST, tr("finance.assistant_templates.starting_balance_date")), FORECAST5=inp.value(FORECAST, tr("finance.assistant_templates.lowest_projected_balance")), FORECAST6=inp.value(FORECAST, tr("finance.assistant_templates.lowest_on")))) + _forecast_tail(inp)  # fmt: skip


def pending_quotations(inp: TemplateInput) -> str:
    result = inp.result(QUOTES)
    if not result.facts:
        return tr("finance.assistant_templates.you_have_not_made_any_quotations", when=inp.when)
    count = inp.amount(QUOTES, tr("finance.assistant_templates.pending_quotations"))
    extra = []
    if inp.amount(QUOTES, tr("finance.assistant_templates.expired_without_a_reply")):
        extra.append(tr("finance.assistant_templates.expired_without_a_reply_2", QUOTES=inp.value(QUOTES, tr("finance.assistant_templates.expired_without_a_reply"))))
    if drafts := inp.amount(QUOTES, tr("finance.assistant_templates.drafts_not_sent")):
        extra.append(tr("finance.assistant_templates.draft_not_sent_yet", QUOTES=inp.value(QUOTES, tr("finance.assistant_templates.drafts_not_sent")), value='s' if drafts != 1 else ''))
    tail = tr("finance.assistant_templates.also", extra=_join(extra)) if extra else ""
    if not count:
        return tr("finance.assistant_templates.no_quotation_is_waiting_for_a", when=inp.when, tail=tail)
    lines = [tr("finance.assistant_templates.quotation_waiting_for_a_reply_together", when=inp.when, QUOTES=inp.value(QUOTES, tr("finance.assistant_templates.pending_quotations")), value='s are' if count != 1 else ' is', QUOTES2=inp.value(QUOTES, tr("finance.assistant_templates.pending_value")))]  # fmt: skip
    lines += [tr("finance.assistant_templates.to_valid_until", r=r['quotation'], r2=r['customer'], r3=r['total'], r4=r['valid_until']) for r in inp.result(QUOTES).rows[:LIST]]
    return "\n".join(lines) + (f"\n{tail.strip()}" if tail else "")


def ca_pack(inp: TemplateInput) -> str:
    result = inp.result(CA_PACK)
    if result.missing:
        return f"{inp.when}, {result.missing[0][0].lower()}{result.missing[0][1:]}"
    return (tr("finance.assistant_templates.your_records_can_go_into_a", when=inp.when))


def invoiced(inp: TemplateInput) -> str:
    result = inp.result(INVOICED)
    if not result.facts:
        return tr("finance.assistant_templates.no_invoices_are_dated_in_this", when=inp.when)
    count = inp.amount(INVOICED, tr("finance.assistant_templates.invoices_issued"))
    text = (tr("finance.assistant_templates.you_invoiced_on_invoice_of_it", when=inp.when, INVOICED=inp.value(INVOICED, tr("finance.assistant_templates.amount_invoiced")), INVOICED2=inp.value(INVOICED, tr("finance.assistant_templates.invoices_issued")), value='s' if count != 1 else '', INVOICED3=inp.value(INVOICED, tr("finance.assistant_templates.still_unpaid"))))  # fmt: skip
    if cancelled := inp.amount(INVOICED, tr("finance.assistant_templates.cancelled_invoices_not_counted")):
        text += (tr("finance.assistant_templates.cancelled_invoice_not_counted", INVOICED=inp.value(INVOICED, tr("finance.assistant_templates.cancelled_invoices_not_counted")), value='s are' if cancelled != 1 else ' is'))  # fmt: skip
    return text + tr("finance.assistant_templates.invoices_are_not_revenue_until_they")


def cash(inp: TemplateInput) -> str:
    result = inp.result(CASH)
    lines = []
    if inp.value(CASH, "Net cash flow") is not None:
        lines.append(tr("finance.assistant_templates.came_in_and_went_out_a", when=inp.when, CASH=inp.value(CASH, tr("finance.assistant_templates.money_in")), CASH2=inp.value(CASH, tr("finance.assistant_templates.money_out")), CASH3=inp.value(CASH, tr("finance.assistant_templates.net_cash_flow"))))
    else:
        lines.append(tr("finance.assistant_templates.your_records_have_no_transactions_so_2", when=inp.when))
    balance = inp.value(CASH, tr("finance.assistant_templates.bank_balance_latest_statement"))
    if balance is not None:
        ends = inp.value(CASH, tr("finance.assistant_templates.statement_ends_on"))
        lines.append(tr("finance.assistant_templates.your_latest_uploaded_bank_statement_shows", value=tr("finance.assistant_templates.to", ends=ends) if ends else '', balance=balance))
    else:
        lines.append(tr("finance.assistant_templates.forqen_doesn_t_know_your_bank"))
    if inp.amount(CASH, tr("finance.assistant_templates.open_invoices")):
        lines.append(tr("finance.assistant_templates.customers_also_owe_you_on_open", CASH=inp.value(CASH, tr("finance.assistant_templates.owed_by_customers_today"))))
    return " ".join(lines) + _demo_note(result)


def unusual(inp: TemplateInput) -> str:
    if empty := _empty(inp, UNUSUAL):
        return empty
    flagged = inp.amount(UNUSUAL, tr("finance.assistant_templates.flagged"))
    checked = inp.value(UNUSUAL, tr("finance.assistant_templates.transactions_checked"))
    if not flagged:
        return tr("finance.assistant_templates.forqen_checked_transactions_and_none_looks", when=inp.when, checked=checked)
    lines = [tr("finance.assistant_templates.forqen_checked_transactions_and_flagged_as", when=inp.when, checked=checked, UNUSUAL=inp.value(UNUSUAL, tr("finance.assistant_templates.flagged")))]
    lines += [f"- {r['date']} · {r['type']} · {r['category']} · {r['amount']} ({r['counterparty']}): {r['reason']}"
              for r in inp.result(UNUSUAL).rows[:LIST]]  # fmt: skip
    lines.append(tr("finance.assistant_templates.flagged_does_not_mean_wrong_check"))
    return "\n".join(lines)


def monthly_trend(inp: TemplateInput) -> str:
    if empty := _empty(inp, TREND):
        return empty
    result = inp.result(TREND)
    lines = [tr("finance.assistant_templates.month_by_month", when=inp.when)]
    lines += [tr("finance.assistant_templates.revenue_expenses_net_profit", r=r['month'], r2=r['revenue'], r3=r['expenses'], r4=r['net_profit']) for r in result.rows]
    lines += [_sentence(m) for m in result.missing if "DEMO DATA" not in m]
    return "\n".join(lines)


def data_coverage(inp: TemplateInput) -> str:
    transactions, invoices = inp.value(COVERAGE, tr("finance.assistant_templates.transactions")), inp.value(COVERAGE, tr("finance.assistant_templates.invoices"))
    span = inp.value(COVERAGE, tr("finance.assistant_templates.date_range"))
    if not inp.amount(COVERAGE, tr("finance.assistant_templates.transactions")):
        return tr("finance.assistant_templates.forqen_has_no_transactions_for_this", when=inp.when, invoices=invoices)
    lines = [tr("finance.assistant_templates.forqen_has_transactions_from_and_invoices", when=inp.when, transactions=transactions, span=span, invoices=invoices)]
    if unclassified := inp.value(COVERAGE, tr("finance.assistant_templates.unclassified_bank_movements_not_in_profit")):
        lines.append(tr("finance.assistant_templates.unclassified_bank_movements_not_counted_in", unclassified=unclassified))
    if inp.value(COVERAGE, tr("finance.assistant_templates.note")):
        lines.append(tr("finance.assistant_templates.some_of_these_records_are_demo"))
    return " ".join(lines)


# ------------------------------------------------------------------ the intents (questions are matched in full)

INTENTS = (
    Intent("finance.performance", (
        rf"(?:analy[sz]e|review|summari[sz]e|explain) {MY}(?:financial|business) performance",
        rf"how (?:did|has|have) {MY}business (?:perform(?:ed)?|done|been doing)",
        rf"how (?:is|was) {MY}business (?:doing|performing)",
        r"how (?:did|have) (?:i|we) do(?:ne)?",
        rf"(?:show )?{MY}(?:financial|business) (?:summary|overview|performance)",
        r"(?:show )?(?:my |our |a )?profit and loss(?: summary| statement)?",
    ), (SUMMARY,), performance),
    Intent("finance.revenue_and_expenses", (
        rf"(?:explain|show|summari[sz]e) {MY}revenue and expenses",
        rf"what (?:are|were) {MY}revenue and expenses",
        rf"{MY}revenue and expenses",
    ), (SUMMARY, REVENUE, EXPENSES), revenue_and_expenses),
    Intent("finance.profit", (
        rf"(?:what (?:is|was)|show) {MY}(?:net )?profit",
        r"did (?:i|we) make (?:a )?profit",
        r"how much (?:net )?profit did (?:i|we) make",
        r"(?:am i|are we|was i|were we) (?:profitable|making (?:a )?profit|making money)",
    ), (SUMMARY,), profit),
    Intent("finance.top_expenses", (
        rf"what (?:are|were) {MY}(?:top|biggest|largest|main) expenses",
        rf"(?:show )?{MY}(?:top|biggest|largest|main) expenses",
        rf"where (?:is|did|does) {MY}money (?:going|go)",
        r"what did (?:i|we) spend (?:the )?most (?:money )?on",
        rf"(?:show )?{MY}expenses by category",
    ), (EXPENSES,), top_expenses),
    Intent("finance.expense_increase", (
        rf"why (?:did|have|has) {MY}expenses (?:go up|gone up|increase|increased|rise|risen|grow|grown)",
        rf"why (?:are|were) {MY}expenses (?:up|higher|so high|increasing|rising)",
        r"why (?:did|have) (?:i|we) spend more",
    ), (COMPARE,), expense_increase, period=PeriodUse.SPECIFIC, explains_causes=True),
    Intent("finance.receivables", (
        rf"(?:review|show|list|check) {MY}(?:outstanding|unpaid|overdue|open) invoices",
        r"who owes (?:me|us)(?: money)?",
        r"(?:which|what) invoices (?:are|is) (?:overdue|outstanding|unpaid)",
        r"how much (?:money )?(?:is owed to (?:me|us)|am i owed|are we owed|do customers owe (?:me|us))",
        rf"{MY}(?:outstanding|unpaid|overdue) invoices",
    ), (RECEIVABLES,), receivables, period=PeriodUse.NONE),
    Intent("finance.cash", (
        r"how much (?:cash|money) (?:do (?:i|we) have|have (?:i|we) got)(?: in (?:the|my|our) bank)?",
        rf"what(?:'s| is| was) {MY}cash(?: position| balance)?",
        rf"(?:show )?{MY}cash position",
        rf"what(?:'s| is| was) {MY}bank balance",
    ), (CASH,), cash),
    Intent("finance.unusual", (
        r"(?:identify|find|show|list|check for|are there|any|flag) (?:any )?(?:unusual|suspicious|odd) transactions",
        r"(?:unusual|suspicious) transactions",
    ), (UNUSUAL,), unusual),
    Intent("finance.monthly_trend", (
        rf"(?:show )?{MY}monthly trend",
        rf"(?:show )?{MY}(?:revenue and expenses|revenue|profit|results) (?:by|each|per) month",
        r"month by month (?:revenue|figures|results)",
    ), (TREND,), monthly_trend),
    Intent("finance.call_today", (
        # "today" is taken out by the matcher as the intent's own period (extra_periods); the list is as of today anyway
        # Not "chase" or "first": "Who should I chase first?" often follows a list of tasks, and the AI has that context
        r"who (?:should|shall|do|must) (?:i|we) (?:call|ring|follow up with)",
        r"who to call",
        rf"(?:show )?{MY}(?:collections?|follow.?up) list",
    ), (FOLLOWUPS,), call_today, period=PeriodUse.NONE, extra_periods=("today",)),
    Intent("finance.owes_most", (
        r"who owes (?:me|us) the most(?: money)?",
        r"which customers? owes? (?:me|us) the most(?: money)?",
    ), (FOLLOWUPS,), owes_most, period=PeriodUse.NONE),
    Intent("finance.pays_late", (
        r"who pays (?:me |us )?late",
        r"which customers? pays? (?:me |us )?late",
        rf"who (?:are|is) {MY}(?:late|slow) payers?",
    ), (BEHAVIOUR,), pays_late, period=PeriodUse.NONE),
    # The phrasings leave out "this week": the matcher takes it out as the intent's period (extra_periods).
    Intent("finance.promises", (
        r"(?:did|has|have) (?:anyone|anybody|any customers?) promised? to pay",
        r"who (?:has )?promised to pay",
        r"(?:any|which) (?:payment )?promises",
    ), (FOLLOWUPS,), promises, extra_periods=("week",), extra_period_required=True),
    Intent("finance.what_i_owe", (
        r"what do (?:i|we) owe(?: (?:my |our )?suppliers)?",
        r"how much do (?:i|we) owe(?: (?:my |our )?suppliers)?",
        rf"(?:show )?{MY}(?:payables|bills to pay|supplier bills)",
    ), (PAYABLES,), what_i_owe, period=PeriodUse.NONE),
    # The phrasings leave out "this week": the matcher takes it out as the intent's period (extra_periods).
    Intent("finance.bills_due", (
        r"(?:which|what) (?:supplier )?bills are due",
        r"(?:which|what) (?:supplier )?bills (?:do|must|should) (?:i|we) pay",
        r"(?:any )?(?:supplier )?bills due",
    ), (BILLS_DUE,), bills_due, extra_periods=("week",), extra_period_required=True),
    Intent("finance.overdue_bills", (
        r"(?:which|what) (?:supplier )?bills are overdue",
        rf"(?:show )?{MY}overdue (?:supplier )?bills",
        r"(?:which|what) suppliers? (?:have i|have we|did i|did we) not paid",
    ), (PAYABLES,), overdue_bills, period=PeriodUse.NONE),
    Intent("finance.run_short", (
        r"(?:will|am) (?:i|we)(?: going to)? (?:run|be) (?:short of|out of|low on) (?:cash|money)",
        r"(?:will|do) (?:i|we) have enough (?:cash|money)",
        r"(?:is|are) (?:there|we) (?:any )?(?:cash shortfall|shortfall)s? coming",
    ), (FORECAST,), run_short, period=PeriodUse.NONE),
    Intent("finance.lowest_balance", (
        rf"what(?:'s| is| will be) {MY}lowest (?:bank )?balance(?: next month| in the next 30 days| this coming month)?",
    ), (FORECAST,), lowest_balance, period=PeriodUse.NONE),
    Intent("finance.cash_in_30_days", (
        # "in 30 days" is taken out by the matcher as the intent's own period (extra_periods)
        r"how much (?:cash|money) will (?:i|we) have",
        rf"what will {MY}(?:cash|bank) balance be",
    ), (FORECAST,), cash_in_30_days, period=PeriodUse.NONE, extra_periods=("next_30_days",), extra_period_required=True),
    Intent("finance.pending_quotations", (
        r"(?:which|what) quotations? (?:are|is) (?:pending|open|outstanding|waiting(?: for a reply)?)",
        rf"(?:show )?{MY}(?:pending|open) quotations?",
        r"(?:any|are there any) pending quotations?",
    ), (QUOTES,), pending_quotations, period=PeriodUse.NONE),
    Intent("finance.ca_pack", (
        rf"(?:prepare|make|create|build|generate|download|get|give me|send me) {MY}(?:ca|accountant'?s?|chartered accountant'?s?) "
        r"(?:monthly |quarterly |yearly |annual )?(?:pack|bundle|package)",
        rf"(?:where is|where can i (?:find|get|download)) {MY}(?:ca|accountant'?s?) (?:monthly |quarterly )?(?:pack|bundle)",
    ), (CA_PACK,), ca_pack),
    Intent("finance.invoiced", (
        r"how much did (?:i|we) (?:invoice|bill)",
        r"how much have (?:i|we) (?:invoiced|billed)",
        rf"what (?:is|was) {MY}(?:total )?invoiced amount",
    ), (INVOICED,), invoiced),
    Intent("finance.data_coverage", (
        rf"what data do you have(?: about {MY}business)?",
        r"what (?:records|data) (?:do you have|have i uploaded|have we uploaded|is in forqen)",
    ), (COVERAGE,), data_coverage, period=PeriodUse.NONE),
)  # fmt: skip

TOPICS = (
    (r"\brevenue\b", 3), (r"\bexpenses?\b", 3), (r"\bspen(?:d|t|ding)\b", 3), (r"\bcosts?\b", 3), (r"\bprofit", 3),
    (r"\bloss(?:es)?\b", 3), (r"\bmargins?\b", 3), (r"\binvoices?\b", 3), (r"\bowe[sd]?\b|\bowing\b", 3),
    (r"\boutstanding\b", 3), (r"\boverdue\b", 3), (r"\breceivables?\b", 3), (r"\bcash\b", 3), (r"\bbank\b", 3),
    (r"\btransactions?\b", 3), (r"\btax(?:es)?\b", 3), (r"\badvert|\bads\b|\bmarketing\b|\broas\b", 3), (r"\bincome\b", 3),
    (r"\bsalar(?:y|ies)\b", 3), (r"\brent\b", 3), (r"\bpromis", 3), (r"\bca pack\b|\baccountant'?s? (?:pack|bundle)\b", 3), (r"\bquotations?\b|\bquotes?\b|\binvoiced\b", 3), (r"\bforecast|\brun (?:short|out) of\b|\blowest balance\b|\bcash outlook\b", 3), (r"\bpayables?\b|\bbills? (?:to pay|due)\b|\bsupplier bills?\b", 3), (r"\bpa(?:y|ys|id) late\b|\blate payers?\b|\bslow payers?\b", 3), (r"\bfinanc", 3), (r"\bunusual\b", 3), (r"\bprofit and loss\b|\bp ?& ?l\b", 3),
    (r"\bcustomers?\b", 1), (r"\bsales?\b", 1), (r"\bmoney\b", 1), (r"\bbusiness\b", 1), (r"\bperform", 1),
)  # fmt: skip

__all__ = ["INTENTS", "TOPICS"]
