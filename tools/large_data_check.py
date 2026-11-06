"""Large data check: how fast is ForQen with three years of a busy business's records?

Builds a temporary database (never data/forqen.db) with one signed-up business holding about 200,000 transactions,
100,000 sales orders with items, 50 products with weekly purchases, monthly counts and daily sales, 500 tasks, 30 staff
and 60 reminders. Everything goes in through the same path as a user's upload (CSV file -> column mapping -> checks ->
import, 10,000 rows per file). Then it times every page and every template answer and prints a table.

    python tools/large_data_check.py                 # build, measure, print; the database is deleted afterwards
    python tools/large_data_check.py --keep DIR      # keep the database in DIR (reuse it with --reuse DIR)
    python tools/large_data_check.py --reuse DIR     # measure an existing large database again (after a code change)

Nothing here is committed data: the generated database lives only in a temporary folder.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import statistics
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PASSWORD = "large-data-check-7"
EMAIL = "owner@large.test"
QUESTIONS = [
    "Analyse my financial performance.", "How is my business doing this financial year?", "Explain my revenue and expenses.",
    "What was my profit this month?", "What are my top expenses in the last 3 months?", "Why did my expenses go up?",
    "Review my outstanding invoices.", "Who owes me money?", "Identify unusual transactions.",
    "Any unusual transactions of all time?", "Show my monthly trend this financial year", "What data do you have about my business?",
    "Which products sold best last month?", "What are my top selling products this month?", "Which customers stopped buying?",
    "Which days are busiest?", "How were sales last month?", "Who are my top customers?", "Which channel brings most of our orders?",
    "Why are my sales higher than revenue received?", "What is running low?", "What should I reorder?", "Do I have dead stock?",
    "What isn't selling?", "What is my stock worth?", "How much did I buy last month?", "What did we use most last week?",
    "Is any stock missing in the last 3 months?", "What is due today?", "What tasks are overdue?", "What do I need to do this week?",
    "Which reminders are coming up?", "Who has the most open tasks?",
]  # fmt: skip


def environment(folder: Path) -> None:
    os.environ.update({"FORQEN_ENV_FILE": "", "FORQEN_ENV": "test", "FORQEN_DEMO_MODE": "false", "FORQEN_AI_PROVIDER": "none",
                       "FORQEN_SEED_DEMO_DATA": "false", "FORQEN_DATABASE_PATH": str(folder / "large.db")})  # fmt: skip


def chunks(rows: list[str], size: int = 10_000):
    for start in range(0, len(rows), size):
        yield start // size, rows[start:start + size]


def build(services, today: date) -> dict[str, float]:
    from forqen.models.business import BusinessProfileInput, BusinessType
    from forqen.modules.admin.models import ReminderDraft, StaffDraft, TaskDraft
    from forqen.modules.finance import importer as fin
    from forqen.modules.inventory import importer as inv
    from forqen.modules.inventory.service import CountEntry
    from forqen.modules.sales import importer as sal

    rng = random.Random(7)
    timings: dict[str, float] = {}
    profile = BusinessProfileInput("Large Traders", "IN", "INR", BusinessType.WHOLESALE_TRADING)
    signed = services.accounts.sign_up(EMAIL, "Large Owner", PASSWORD, business=profile)
    ctx = services.access.open_business(signed.principal, services.access.accessible_businesses(signed.principal)[0][0].id)
    services.businesses.complete_setup(ctx, profile, ai_enabled=False, fy_start_month=4)
    start = today - timedelta(days=3 * 365)
    days = [start + timedelta(days=i) for i in range((today - start).days)]
    customers = [f"Customer {i:03d}" for i in range(300)]
    suppliers = [f"Supplier {i:02d}" for i in range(50)]
    products = [f"Product {i:02d}" for i in range(50)]

    t = time.perf_counter()  # ---------------------------------------------------------- 200,000 transactions
    rows = []
    for n in range(200_000):
        day = days[n * len(days) // 200_000]
        if n % 3:
            rows.append(f"{day:%d/%m/%Y},Sale {n},Product sales,Income,{rng.randint(500, 90_000)}.{rng.randint(0, 99):02d},"
                        f"{rng.choice(customers)},Paid")  # fmt: skip
        else:
            category = rng.choice(["Rent", "Utilities", "Salaries", "Stock purchases", "Transport", "Advertising"])
            rows.append(f"{day:%d/%m/%Y},Expense {n},{category},Expense,{rng.randint(200, 60_000)},{rng.choice(suppliers)},Paid")
    for i, part in chunks(rows):
        data = ("Date,Description,Category,Transaction type,Amount,Customer or supplier,Payment status\n" + "\n".join(part)).encode()
        table = fin.read_table(data, f"bank-{i}.csv")
        report = fin.validate_rows(fin.build_staging(table, fin.guess_mapping(table.columns)), fin.ParseOptions(today=today))
        services.finance.import_transactions(ctx, fin.build_plan(report, {c.row for c in report.checks}, source_name=f"bank-{i}.csv"))
    timings["import 200,000 transactions"] = time.perf_counter() - t

    t = time.perf_counter()  # ---------------------------------------------------------- 100,000 orders, 2 items each
    rows = []
    for n in range(100_000):
        day = days[n * len(days) // 100_000]
        customer, channel = rng.choice(customers), rng.choice(["B2B", "Counter", "Delivery platform"])
        for _ in range(2):
            qty, price = rng.randint(1, 20), rng.randint(50, 2_000)
            rows.append(f"SO-{n},{day:%d/%m/%Y},{customer},{rng.choice(products)},{qty},piece,{price},{qty * price},{channel},Completed")
    for i, part in chunks(rows):
        data = ("Order reference,Order date,Customer,Product,Quantity,Unit,Unit price,Line total,Channel,Status\n" + "\n".join(part)).encode()
        table = sal.read_table(data, f"sales-{i}.csv")
        report = sal.validate_sales_rows(sal.build_staging(table, sal.guess_mapping(table.columns, sal.Shape.LINES)),
                                         sal.SalesParseOptions(sal.Shape.LINES, today=today))  # fmt: skip
        services.sales.import_orders(ctx, sal.build_plan(report), source_name=f"sales-{i}.csv", shape="lines", rows_in_file=len(part),
                                     confirmed_new=True)  # fmt: skip
    timings["import 100,000 orders (200,000 items)"] = time.perf_counter() - t

    t = time.perf_counter()  # ---------------------------------------------------------- stock: weekly purchases, monthly counts
    rows = []
    for w, day in enumerate(days[::7]):
        for p, product in enumerate(products):
            qty = rng.randint(80, 300)
            rows.append(f"PB-{w}-{p // 10},{day:%d/%m/%Y},{suppliers[p // 10]},{product},{qty},piece,{rng.randint(40, 1_500)},")
    for i, part in chunks(rows):
        data = ("Purchase reference,Purchase date,Supplier,Product,Quantity,Unit,Unit cost,Line total\n" + "\n".join(part)).encode()
        table = inv.read_table(data, f"bills-{i}.csv")
        staging = inv.build_staging(table, inv.guess_mapping(table.columns, inv.ImportKind.PURCHASES))
        report = inv.validate_purchase_rows(staging, inv.InventoryParseOptions(today=today), known_products=services.inventory.known_products(ctx))
        services.inventory.import_purchases(ctx, report, source_name=f"bills-{i}.csv", confirmed=True)
    tracked = {p.name: p for p in services.inventory.products(ctx)}
    for month_end in [d for d in days if (d + timedelta(days=1)).day == 1]:
        services.inventory.record_counts(ctx, [CountEntry(tracked[name].id, rng.randint(0, 400)) for name in products], month_end)
    timings[f"import {len(rows):,} purchase lines and 36 monthly counts"] = time.perf_counter() - t

    t = time.perf_counter()  # ---------------------------------------------------------- admin
    staff = [services.admin.add_staff(ctx, StaffDraft(f"Staff member {i}", "Sales")) for i in range(30)]
    for i in range(500):
        services.admin.add_task(ctx, TaskDraft(f"Task {i}", assignee_staff_id=rng.choice(staff), due_date=today + timedelta(days=rng.randint(-60, 60))))
    for i in range(60):
        services.admin.add_reminder(ctx, ReminderDraft(f"Reminder {i}", today + timedelta(days=rng.randint(-10, 90))))
    timings["add 30 staff, 500 tasks, 60 reminders"] = time.perf_counter() - t
    return timings


def measure(services, rounds: int) -> dict:
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from forqen.config import PROJECT_ROOT

    signed = services.accounts.sign_in(EMAIL, PASSWORD)
    ctx = services.access.open_business(signed.principal, services.access.accessible_businesses(signed.principal)[0][0].id)
    pages: dict[str, list[float]] = {}
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=600)
    at.session_state["fq_session_token"] = signed.token
    at.run()
    registered = {info.get("url_pathname") or "home": h for h, info in at._registered_pages.items()}
    for page_hash in registered.values():  # one untimed pass: the first read of a large file is the disk, not ForQen
        at._page_hash = page_hash
        at.run()
    for _ in range(rounds):
        for url_path, page_hash in registered.items():
            at._page_hash = page_hash
            t = time.perf_counter()
            at.run()
            pages.setdefault(url_path, []).append(time.perf_counter() - t)
            if at.exception:
                pages[url_path].append(float("nan"))
                print(f"  ! {url_path}: {at.exception[0].value}", file=sys.stderr)
    # The first view after a change: records are loaded again (pages reuse loaded records until something changes).
    first: dict[str, float] = {}
    for url_path, page_hash in registered.items():
        with services.db.transaction() as conn:  # a change to a business record, as an import or an edit would make
            conn.execute("UPDATE businesses SET updated_at = updated_at WHERE id = ?", (ctx.business.id,))
        at._page_hash = page_hash
        t = time.perf_counter()
        at.run()
        first[url_path] = time.perf_counter() - t
        print(f"  first view of {url_path}: {first[url_path]:.2f} s", flush=True)
    answers: dict[str, tuple[float, str]] = {}
    for question in QUESTIONS:
        times, mode = [], ""
        for _ in range(rounds):
            t = time.perf_counter()
            answer = services.assistant.answer(ctx, question)
            times.append(time.perf_counter() - t)
            mode = answer.mode.value
        answers[question] = (statistics.median(times), mode)
        print(f"  {question} {answers[question][0]:.2f} s", flush=True)
    st.cache_resource.clear()
    return {"pages": {k: statistics.median(v) for k, v in pages.items()}, "first_view": first, "answers": answers}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keep", type=Path, help="build into this folder and keep it")
    parser.add_argument("--reuse", type=Path, help="measure the database already built in this folder")
    parser.add_argument("--rounds", type=int, default=2, help="times each page and answer is measured (median shown)")
    parser.add_argument("--json", type=Path, help="also write the timings to this file")
    args = parser.parse_args()
    folder = args.reuse or args.keep or Path(tempfile.mkdtemp(prefix="forqen-large-"))
    folder.mkdir(parents=True, exist_ok=True)
    environment(folder)

    from forqen.app_factory import build_services

    services = build_services()
    today = services.finance.today()
    report: dict = {"built": {}}
    if not args.reuse:
        print(f"Building three years of records in {folder} ...")
        report["built"] = build(services, today)
        for step, seconds in report["built"].items():
            print(f"  {step}: {seconds:,.0f} s")
    print("Measuring pages and template answers ...")
    report.update(measure(services, args.rounds))
    print("\nPage                       seconds (median)   first view after a change")
    for page, seconds in sorted(report["pages"].items(), key=lambda kv: -kv[1]):
        cold = report["first_view"].get(page, float("nan"))
        print(f"  {page:<30} {seconds:6.2f}{'  over 3 s' if seconds > 3 else '          '}  {cold:6.2f}{'  over 3 s' if cold > 3 else ''}")
    print("\nTemplate answer (median)                                      seconds  mode")
    for question, (seconds, mode) in sorted(report["answers"].items(), key=lambda kv: -kv[1][0]):
        print(f"  {question:<60} {seconds:6.2f}  {mode}{'  over 3 s' if seconds > 3 else ''}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    if not (args.keep or args.reuse):
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
