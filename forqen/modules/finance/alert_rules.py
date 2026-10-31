"""Finance's alert rules (forqen/services/alerts.py). Each reads Finance's existing calculations, read only."""

from __future__ import annotations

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
        figures = [("Lowest balance", rupees(low.closing_paise)), ("On", f"{low.day:%d %b %Y}"),
                   ("First day " + ("below zero" if below_zero else "below the safety buffer"), f"{first:%d %b %Y}")]  # fmt: skip
        if result.safety_buffer_paise is not None:
            figures.append(("Safety buffer", rupees(result.safety_buffer_paise)))
        title = (f"Cash may run out by {first:%d %b}" if below_zero else f"Cash may drop below your safety buffer by {first:%d %b}")
        return [Alert("finance.cash_shortfall", "finance.cash_shortfall", "finance", Severity.URGENT if below_zero else Severity.IMPORTANT,
                      title, f"The cash forecast's lowest point is {rupees(low.closing_paise)} on {low.day:%d %b %Y}.", tuple(figures),
                      ("finance-forecast", "Open the cash forecast"), "below_zero" if below_zero else "below_buffer",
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
                             f"{row.customer_name}: oldest invoice {oldest} days overdue",
                             f"{rupees(row.overdue_paise)} overdue on {len(row.invoices)} invoice{'s' if len(row.invoices) != 1 else ''}; "
                             f"the oldest, {row.oldest.invoice_number}, was due {row.oldest.due_date:%d %b %Y}.",
                             (("Overdue", rupees(row.overdue_paise)), ("Oldest invoice", row.oldest.invoice_number),
                              ("Days overdue", str(oldest)), ("Threshold crossed", f"{level} days")),
                             ("finance-collections", "Open Collections"), f"{level}:{','.join(past)}", row.overdue_paise,
                             parties=((row.customer_name, "Customer"),)))  # fmt: skip
        return out

    def broken_promises(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        return [Alert(f"finance.broken_promise:{row.key}", "finance.broken_promise", "finance", Severity.URGENT,
                      f"{row.customer_name} missed the promised payment date",
                      f"They promised to pay by {row.promised_date:%d %b %Y}; {rupees(row.overdue_paise)} is still overdue.",
                      (("Promised by", f"{row.promised_date:%d %b %Y}"), ("Still overdue", rupees(row.overdue_paise))),
                      ("finance-collections", "Follow up in Collections"), row.promised_date.isoformat(), row.overdue_paise,
                      parties=((row.customer_name, "Customer"),))
                for row in finance.collections(ctx) if row.promise_passed and row.promised_date]  # fmt: skip

    def bills_overdue(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        late = [v for v in finance.bills(ctx) if v.status is BillStatus.OVERDUE]
        if not late:
            return []
        total = sum(v.outstanding_paise for v in late)
        oldest = max(late, key=lambda v: v.days_overdue)
        return [Alert("finance.bills_overdue", "finance.bills_overdue", "finance", Severity.URGENT,
                      f"{len(late)} supplier bill{'s are' if len(late) != 1 else ' is'} overdue",
                      f"{rupees(total)} is past its due date; the oldest is {oldest.bill.bill_number} from {oldest.bill.supplier_name}, "
                      f"{oldest.days_overdue} days overdue.",
                      (("Overdue", rupees(total)), ("Bills", str(len(late))), ("Oldest", f"{oldest.days_overdue} days")),
                      ("finance-bills", "Open Bills to pay"), ",".join(str(v.bill.id) for v in sorted(late, key=lambda v: v.bill.id)), total,
                      parties=((oldest.bill.supplier_name, "Supplier"),))]  # fmt: skip

    def bills_due_soon(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        today = finance.today()
        soon = [v for v in finance.bills(ctx) if v.outstanding_paise > 0 and today <= v.bill.due_date <= today + timedelta(days=t["days"])]
        if not soon:
            return []
        total = sum(v.outstanding_paise for v in soon)
        first = min(soon, key=lambda v: v.bill.due_date)
        return [Alert("finance.bills_due_soon", "finance.bills_due_soon", "finance", Severity.IMPORTANT,
                      f"{len(soon)} supplier bill{'s' if len(soon) != 1 else ''} due in the next {t['days']} days",
                      f"{rupees(total)} falls due by {today + timedelta(days=t['days']):%d %b %Y}; the first is {first.bill.bill_number} from "
                      f"{first.bill.supplier_name} on {first.bill.due_date:%d %b %Y}.",
                      (("Due", rupees(total)), ("Bills", str(len(soon))), ("First due", f"{first.bill.due_date:%d %b %Y}")),
                      ("finance-bills", "Open Bills to pay"), ",".join(str(v.bill.id) for v in sorted(soon, key=lambda v: v.bill.id)), total,
                      parties=((first.bill.supplier_name, "Supplier"),))]  # fmt: skip

    def link_suggestions(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        found = finance.link_suggestions(ctx)
        if not found:
            return []
        invoices = sum(s.kind == "invoice" for s in found)
        return [Alert("finance.link_suggestions", "finance.link_suggestions", "finance", Severity.INFO,
                      f"{len(found)} payment{'s' if len(found) != 1 else ''} could be linked",
                      "Transactions name one of your invoices or bills. Review them: nothing is linked until you tap Link.",
                      (("To invoices", str(invoices)), ("To bills", str(len(found) - invoices))),
                      ("finance-invoices" if invoices else "finance-bills", "Review the suggestions"),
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
                                 f"{category} expenses are up this month",
                                 f"{rupees(now)} so far in {month:%B} against an average of {rupees(average)} a month over the previous 3 months.",
                                 (("This month so far", rupees(now)), ("Average of the 3 months before", rupees(average)),
                                  ("Above the average by", rupees(now - average))),
                                 ("finance-transactions", "See the transactions"), f"{month:%Y-%m}", now))  # fmt: skip
        return out

    def unusual(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        today = finance.today()
        recent = filter_transactions(finance.transactions(ctx), TransactionFilter(today - timedelta(days=UNUSUAL_COMPARE_DAYS), today))
        since = today - timedelta(days=t["days"] - 1)
        return [Alert(f"finance.unusual:{a.transaction.id}", "finance.unusual", "finance", Severity.INFO,
                      f"Unusual transaction on {a.transaction.date:%d %b}: {rupees(a.transaction.amount_paise)}",
                      f"{a.transaction.description}. {a.reason}",
                      (("Amount", rupees(a.transaction.amount_paise)), ("Date", f"{a.transaction.date:%d %b %Y}"),
                       ("Category", a.transaction.category)),
                      ("finance-insights", "Open Financial Insights"), a.rule, a.transaction.amount_paise,
                      parties=((a.transaction.counterparty, "Party"),) if a.transaction.counterparty.strip() else ())
                for a in find_unusual_transactions(recent) if a.transaction.date >= since]  # fmt: skip

    view = Permission.FINANCE_VIEW
    return AlertManifest("finance", "Finance", (
        AlertRule("finance.cash_shortfall", "Cash shortfall", "Urgent when the cash forecast goes below zero within the next 30 days; "
                  "important when it goes below your safety buffer (set on the Cash forecast page).", view, cash_shortfall),
        AlertRule("finance.bills_overdue", "Supplier bills overdue", "Urgent when a supplier bill is past its due date and not fully paid.",
                  view, bills_overdue),
        AlertRule("finance.broken_promise", "Promised payment missed", "Urgent when the date a customer promised to pay by has passed and "
                  "they still owe an overdue amount.", view, broken_promises),
        AlertRule("finance.overdue_customer", "Customer overdue", "When a customer's oldest unpaid invoice is {first} days overdue, and "
                  "again at {second} and {third} days.", view, overdue_customers,
                  (Threshold("first", "First alert after (days overdue)", 30, "days", 1, 365),
                   Threshold("second", "Second alert after (days overdue)", 60, "days", 1, 365),
                   Threshold("third", "Third alert after (days overdue)", 90, "days", 1, 365))),
        AlertRule("finance.bills_due_soon", "Supplier bills due soon", "When a supplier bill is due within the next {days} days.", view,
                  bills_due_soon, (Threshold("days", "Days ahead", 3, "days", 1, 30),)),
        AlertRule("finance.expense_spike", "Expenses up in a category", "When a category's expenses this month are at least {percent}% "
                  "above its average for the previous 3 months and at least ₹{rupees} above it.", view, expense_spike,
                  (Threshold("percent", "Above the average by at least (%)", 50, "percent", 1, 1000),
                   Threshold("rupees", "And by at least (₹)", 10_000, "rupees", 0, 1_00_00_000))),
        AlertRule("finance.link_suggestions", "Payment links to review", "When a transaction names one of your invoices or bills and could "
                  "be linked to it.", view, link_suggestions),
        AlertRule("finance.unusual", "Unusual transaction", "When the unusual-transaction check flags a transaction from the last {days} "
                  "days (compared with the last 90 days).", view, unusual, (Threshold("days", "Look back (days)", 14, "days", 1, 90),)),
    ))  # fmt: skip


__all__ = ["finance_alerts"]
