"""Finance's alert rules (forqen/services/alerts.py). Each reads Finance's existing calculations, read only."""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

from collections import defaultdict
from collections.abc import Mapping
from datetime import date, timedelta

from forqen.models.identity import Permission
from forqen.services.alerts import Alert, AlertManifest, AlertRule, Severity, Threshold
from forqen.services.auth import BusinessContext

from .anomalies import find_unusual_transactions
from .bills import BillStatus
from .calculations import TransactionFilter, filter_transactions
from .models import ProfitEffect
from .money import format_inr

UNUSUAL_COMPARE_DAYS = 90  # the detector compares each transaction with the last 90 days


def rupees(paise: int) -> str:
    return format_inr(paise, decimals=2 if paise % 100 else 0)


def _months_back(day: date, n: int) -> date:
    index = day.year * 12 + day.month - 1 - n
    return date(index // 12, index % 12 + 1, 1)


def finance_alerts(finance, forecast) -> AlertManifest:
    """`finance`: FinanceService; `forecast`: ForecastService."""

    def cash_shortfall(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        result = forecast.forecast(ctx, 30)
        if result is None or not (result.below_zero or result.below_buffer):
            return []
        low = result.lowest
        below_zero = bool(result.below_zero)
        first = (result.below_zero or result.below_buffer)[0]
        figures = [(tr("finance.alert_rules.lowest_balance"), rupees(low.closing_paise)), (tr("finance.alert_rules.on"), f"{low.day:%d %b %Y}"),
                   (tr("finance.alert_rules.first_day") + (tr("finance.alert_rules.below_zero") if below_zero else tr("finance.alert_rules.below_the_safety_buffer")), f"{first:%d %b %Y}")]  # fmt: skip
        if result.safety_buffer_paise is not None:
            figures.append((tr("finance.alert_rules.safety_buffer"), rupees(result.safety_buffer_paise)))
        title = (tr("finance.alert_rules.cash_may_run_out_by", first=first) if below_zero else tr("finance.alert_rules.cash_may_drop_below_your_safety", first=first))
        return [Alert("finance.cash_shortfall", "finance.cash_shortfall", "finance", Severity.URGENT if below_zero else Severity.IMPORTANT,
                      title, tr("finance.alert_rules.the_cash_forecast_s_lowest_point", closing_paise=rupees(low.closing_paise), day=low.day), tuple(figures),
                      ("finance-forecast", tr("finance.alert_rules.open_the_cash_forecast")), "below_zero" if below_zero else "below_buffer",
                      max(0, (result.safety_buffer_paise or 0) - low.closing_paise))]  # fmt: skip

    def overdue_customers(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        levels = sorted({t["first"], t["second"], t["third"]})
        out = []
        for row in finance.collections(ctx):
            oldest = row.oldest.days_overdue
            if oldest < levels[0]:
                continue
            level = max(lv for lv in levels if oldest >= lv)
            past = sorted(i.invoice_number for i in row.invoices if i.days_overdue >= levels[0])
            out.append(Alert(f"finance.overdue_customer:{row.key}", "finance.overdue_customer", "finance", Severity.IMPORTANT,
                             tr("finance.alert_rules.oldest_invoice_days_overdue", customer_name=row.customer_name, oldest=oldest),
                             tr("finance.alert_rules.overdue_on_invoice_the_oldest_was", overdue_paise=rupees(row.overdue_paise), invoices=len(row.invoices), value='s' if len(row.invoices) != 1 else '', invoice_number=row.oldest.invoice_number, due_date=row.oldest.due_date),
                             ((tr("finance.alert_rules.overdue"), rupees(row.overdue_paise)), (tr("finance.alert_rules.oldest_invoice"), row.oldest.invoice_number),
                              (tr("finance.alert_rules.days_overdue"), str(oldest)), (tr("finance.alert_rules.threshold_crossed"), tr("finance.alert_rules.days_count", days=level))),
                             ("finance-collections", tr("finance.alert_rules.open_collections")), f"{level}:{','.join(past)}", row.overdue_paise,
                             parties=((row.customer_name, tr("finance.alert_rules.customer")),)))  # fmt: skip
        return out

    def broken_promises(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        return [Alert(f"finance.broken_promise:{row.key}", "finance.broken_promise", "finance", Severity.URGENT,
                      tr("finance.alert_rules.missed_the_promised_payment_date", customer_name=row.customer_name),
                      tr("finance.alert_rules.they_promised_to_pay_by_is", promised_date=row.promised_date, overdue_paise=rupees(row.overdue_paise)),
                      ((tr("finance.alert_rules.promised_by"), f"{row.promised_date:%d %b %Y}"), (tr("finance.alert_rules.still_overdue"), rupees(row.overdue_paise))),
                      ("finance-collections", tr("finance.alert_rules.follow_up_in_collections")), row.promised_date.isoformat(), row.overdue_paise,
                      parties=((row.customer_name, tr("finance.alert_rules.customer")),))
                for row in finance.collections(ctx) if row.promise_passed and row.promised_date]  # fmt: skip

    def bills_overdue(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        late = [v for v in finance.bills(ctx) if v.status is BillStatus.OVERDUE]
        if not late:
            return []
        total = sum(v.outstanding_paise for v in late)
        oldest = max(late, key=lambda v: v.days_overdue)
        return [Alert("finance.bills_overdue", "finance.bills_overdue", "finance", Severity.URGENT,
                      tr("finance.alert_rules.supplier_bill_overdue", late=len(late), value='s are' if len(late) != 1 else ' is'),
                      tr("finance.alert_rules.is_past_its_due_date_the", total=rupees(total), bill_number=oldest.bill.bill_number, supplier_name=oldest.bill.supplier_name, days_overdue=oldest.days_overdue),
                      ((tr("finance.alert_rules.overdue"), rupees(total)), (tr("finance.alert_rules.bills"), str(len(late))), (tr("finance.alert_rules.oldest"), tr("finance.alert_rules.days_count", days=oldest.days_overdue))),
                      ("finance-bills", tr("finance.alert_rules.open_bills_to_pay")), ",".join(str(v.bill.id) for v in sorted(late, key=lambda v: v.bill.id)), total,
                      parties=((oldest.bill.supplier_name, tr("finance.alert_rules.supplier")),))]  # fmt: skip

    def bills_due_soon(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        today = finance.today()
        soon = [v for v in finance.bills(ctx) if v.outstanding_paise > 0 and today <= v.bill.due_date <= today + timedelta(days=t["days"])]
        if not soon:
            return []
        total = sum(v.outstanding_paise for v in soon)
        first = min(soon, key=lambda v: v.bill.due_date)
        return [Alert("finance.bills_due_soon", "finance.bills_due_soon", "finance", Severity.IMPORTANT,
                      tr("finance.alert_rules.supplier_bill_due_in_the_next", soon=len(soon), value='s' if len(soon) != 1 else '', t=t['days']),
                      tr("finance.alert_rules.falls_due_by_the_first_is", total=rupees(total), value=today + timedelta(days=t['days']), bill_number=first.bill.bill_number, supplier_name=first.bill.supplier_name, due_date=first.bill.due_date),
                      ((tr("finance.alert_rules.due"), rupees(total)), (tr("finance.alert_rules.bills"), str(len(soon))), (tr("finance.alert_rules.first_due"), f"{first.bill.due_date:%d %b %Y}")),
                      ("finance-bills", tr("finance.alert_rules.open_bills_to_pay")), ",".join(str(v.bill.id) for v in sorted(soon, key=lambda v: v.bill.id)), total,
                      parties=((first.bill.supplier_name, tr("finance.alert_rules.supplier")),))]  # fmt: skip

    def link_suggestions(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        found = finance.link_suggestions(ctx)
        if not found:
            return []
        invoices = sum(s.kind == "invoice" for s in found)
        return [Alert("finance.link_suggestions", "finance.link_suggestions", "finance", Severity.INFO,
                      tr("finance.alert_rules.payment_could_be_linked", found=len(found), value='s' if len(found) != 1 else ''),
                      tr("finance.alert_rules.transactions_name_one_of_your_invoices"),
                      ((tr("finance.alert_rules.to_invoices"), str(invoices)), (tr("finance.alert_rules.to_bills"), str(len(found) - invoices))),
                      ("finance-invoices" if invoices else "finance-bills", tr("finance.alert_rules.review_the_suggestions")),
                      ",".join(sorted(s.key for s in found)), len(found))]  # fmt: skip

    def expense_spike(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        today = finance.today()
        month = today.replace(day=1)
        earlier = _months_back(today, 3)
        totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # category: [this month, the 3 months before]
        for txn in filter_transactions(finance.transactions(ctx), TransactionFilter(earlier, today)):
            sign = {ProfitEffect.EXPENSE: 1, ProfitEffect.EXPENSE_REDUCTION: -1}.get(txn.txn_type.effect)
            if sign:
                totals[txn.category][0 if txn.date >= month else 1] += sign * txn.amount_paise
        out = []
        for category, (now, before) in sorted(totals.items()):
            # average = before / 3; "at least P% above": now >= average × (100 + P) / 100, in whole numbers
            if now * 300 >= before * (100 + t["percent"]) and now * 3 - before >= t["rupees"] * 300 and now > 0:
                average = before // 3
                out.append(Alert(f"finance.expense_spike:{category}:{month:%Y-%m}", "finance.expense_spike", "finance", Severity.IMPORTANT,
                                 tr("finance.alert_rules.expenses_are_up_this_month", category=category),
                                 tr("finance.alert_rules.so_far_in_against_an_average", now=rupees(now), month=month, average=rupees(average)),
                                 ((tr("finance.alert_rules.this_month_so_far"), rupees(now)), (tr("finance.alert_rules.average_of_the_3_months_before"), rupees(average)),
                                  (tr("finance.alert_rules.above_the_average_by"), rupees(now - average))),
                                 ("finance-transactions", tr("finance.alert_rules.see_the_transactions")), f"{month:%Y-%m}", now))  # fmt: skip
        return out

    def unusual(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        today = finance.today()
        recent = filter_transactions(finance.transactions(ctx), TransactionFilter(today - timedelta(days=UNUSUAL_COMPARE_DAYS), today))
        since = today - timedelta(days=t["days"] - 1)
        return [Alert(f"finance.unusual:{a.transaction.id}", "finance.unusual", "finance", Severity.INFO,
                      tr("finance.alert_rules.unusual_transaction_on", date=a.transaction.date, amount_paise=rupees(a.transaction.amount_paise)),
                      f"{a.transaction.description}. {a.reason}",
                      ((tr("finance.alert_rules.amount"), rupees(a.transaction.amount_paise)), (tr("finance.alert_rules.date"), f"{a.transaction.date:%d %b %Y}"),
                       (tr("finance.alert_rules.category"), a.transaction.category)),
                      ("finance-insights", tr("finance.alert_rules.open_financial_insights")), a.rule, a.transaction.amount_paise,
                      parties=((a.transaction.counterparty, tr("finance.alert_rules.party")),) if a.transaction.counterparty.strip() else ())
                for a in find_unusual_transactions(recent) if a.transaction.date >= since]  # fmt: skip

    view = Permission.FINANCE_VIEW
    return AlertManifest("finance", lt("finance.alert_rules.finance"), (
        AlertRule("finance.cash_shortfall", lt("finance.alert_rules.cash_shortfall"), lt("finance.alert_rules.urgent_when_the_cash_forecast_goes"), view, cash_shortfall),
        AlertRule("finance.bills_overdue", lt("finance.alert_rules.supplier_bills_overdue"), lt("finance.alert_rules.urgent_when_a_supplier_bill_is"),
                  view, bills_overdue),
        AlertRule("finance.broken_promise", lt("finance.alert_rules.promised_payment_missed"), lt("finance.alert_rules.urgent_when_the_date_a_customer"), view, broken_promises),
        AlertRule("finance.overdue_customer", lt("finance.alert_rules.customer_overdue"), lt("finance.alert_rules.when_a_customer_s_oldest_unpaid"), view, overdue_customers,
                  (Threshold("first", lt("finance.alert_rules.first_alert_after_days_overdue"), 30, "days", 1, 365),
                   Threshold("second", lt("finance.alert_rules.second_alert_after_days_overdue"), 60, "days", 1, 365),
                   Threshold("third", lt("finance.alert_rules.third_alert_after_days_overdue"), 90, "days", 1, 365))),
        AlertRule("finance.bills_due_soon", lt("finance.alert_rules.supplier_bills_due_soon"), lt("finance.alert_rules.when_a_supplier_bill_is_due"), view,
                  bills_due_soon, (Threshold("days", lt("finance.alert_rules.days_ahead"), 3, "days", 1, 30),)),
        AlertRule("finance.expense_spike", lt("finance.alert_rules.expenses_up_in_a_category"), lt("finance.alert_rules.when_a_category_s_expenses_this"), view, expense_spike,
                  (Threshold("percent", lt("finance.alert_rules.above_the_average_by_at_least"), 50, "percent", 1, 1000),
                   Threshold("rupees", lt("finance.alert_rules.and_by_at_least"), 10_000, "rupees", 0, 1_00_00_000))),
        AlertRule("finance.link_suggestions", lt("finance.alert_rules.payment_links_to_review"), lt("finance.alert_rules.when_a_transaction_names_one_of"), view, link_suggestions),
        AlertRule("finance.unusual", lt("finance.alert_rules.unusual_transaction"), lt("finance.alert_rules.when_the_unusual_transaction_check_flags"), view, unusual, (Threshold("days", lt("finance.alert_rules.look_back_days"), 14, "days", 1, 90),)),
    ))  # fmt: skip


__all__ = ["finance_alerts"]
