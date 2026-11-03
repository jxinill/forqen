"""Deterministic extraction from CSV/XLSX tables and text-based PDFs.

Nothing here guesses silently: values that cannot be read stay None and the record is flagged,
and the direction of money (in/out) is only set from evidence — separate debit/credit columns,
a Dr/Cr indicator, a minus sign, or the change in the running balance.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import csv
import hashlib
import io
import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pandas as pd

from forqen.errors import ValidationError

from forqen.services.importing.dates import DateFormat, parse_date
from forqen.services.importing.tables import cell_text
from ..models import TransactionType, clean_text, normalise_key
from forqen.services.importing.amounts import parse_amount
from .classify import classify
from .models import DocumentType, Direction, ExtractedDocument, ExtractedRecord, ReportedFigure
from forqen.services.importing.uploads import read_pdf_text, validate_upload

MAX_ROWS = 10_000
EXCERPT_CHARS = 15_000

FIELDS: dict[str, tuple[str, ...]] = {
    "date": ("date", "txn date", "transaction date", "value date", "posting date", "tran date", "entry date"),
    "description": ("description", "narration", "particulars", "details", "remarks", "transaction details",
                    "transaction remarks", "memo"),
    "debit": ("debit", "withdrawal", "withdrawals", "withdrawal amt", "withdrawal amount", "debit amount", "dr amount",
              "paid out", "money out", "dr"),
    "credit": ("credit", "deposit", "deposits", "deposit amt", "deposit amount", "credit amount", "cr amount",
               "paid in", "money in", "cr"),
    "amount": ("amount", "transaction amount", "amount inr", "amount rs", "value", "txn amount"),
    "indicator": ("dr cr", "cr dr", "debit credit", "transaction type", "type", "dr/cr"),
    "balance": ("balance", "closing balance", "running balance", "available balance", "balance inr"),
    "reference": ("reference", "ref no", "ref", "chq no", "cheque no", "chq ref no", "utr", "transaction id",
                  "chq./ref.no.", "instrument no"),
    "currency": ("currency", "ccy"),
    "category": ("category", "head", "expense head", "account head"),
    "counterparty": ("party", "payee", "payer", "customer", "supplier", "vendor", "beneficiary", "counterparty",
                     "customer or supplier", "name", "merchant"),
}  # fmt: skip

_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
DATE_RE = rf"(?:\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{2,4}}|\d{{1,2}}[ -](?:{_MONTHS})[a-z]*[ -,]*\d{{2,4}}|\d{{4}}-\d{{2}}-\d{{2}})"
AMOUNT_RE = r"\(?-?(?:₹|rs\.?\s?|inr\s?)?\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})|\(?-?(?:₹|rs\.?\s?|inr\s?)?\d+\.\d{2}\)?"
_TRAILING_AMOUNTS = re.compile(rf"((?:\s+(?:{AMOUNT_RE})\)?(?:\s*(?:cr|dr)\b)?){{1,3}})\s*$", re.IGNORECASE)
_AMOUNT_TOKEN = re.compile(rf"({AMOUNT_RE})\)?(?:\s*(cr|dr)\b)?", re.IGNORECASE)
_LINE_START = re.compile(rf"^\s*(?P<date>{DATE_RE})\s+(?P<rest>.+)$", re.IGNORECASE)
_OPENING = re.compile(rf"(opening balance|balance b/?f|brought forward)[^\d\-(]*(?P<amt>{AMOUNT_RE})\)?(?:\s*(?P<s>cr|dr)\b)?", re.IGNORECASE)
_CLOSING = re.compile(rf"(closing balance|balance c/?f|carried forward)[^\d\-(]*(?P<amt>{AMOUNT_RE})\)?(?:\s*(?P<s>cr|dr)\b)?", re.IGNORECASE)
_PERIOD = re.compile(rf"(?:period|from|for the period)\s*:?\s*(?P<a>{DATE_RE})\s*(?:to|till|until|-|–)\s*(?P<b>{DATE_RE})", re.IGNORECASE)
_BALANCE_ROW = re.compile(r"opening balance|closing balance|balance b/?f|balance c/?f|brought forward|carried forward", re.IGNORECASE)
_SKIP_LINE = re.compile(r"^\s*(page \d|total|sub ?total|grand total|statement summary|\*+|-{3,})", re.IGNORECASE)

_CURRENCY_MARKERS = {
    "INR": (r"₹", lt("finance.documents.extract.binr_b"), lt("finance.documents.extract.brs_s_d"), r"rupees"),
    "USD": (lt("finance.documents.extract.busd_b"), lt("finance.documents.extract.us"), r"\$\s?\d"),
    "EUR": (lt("finance.documents.extract.beur_b"), r"€"),
    "GBP": (lt("finance.documents.extract.bgbp_b"), r"£"),
    "AED": (lt("finance.documents.extract.baed_b"),),
}

_PNL_LINES = (
    (lt("finance.documents.extract.revenue"), lt("finance.documents.extract.total_revenue_sales_turnover_income_from")),
    (lt("finance.documents.extract.cost_of_goods_sold"), lt("finance.documents.extract.cost_of_goods_sold_sales_cogs")),
    (lt("finance.documents.extract.gross_profit"), lt("finance.documents.extract.gross_profit_loss_b")),
    (lt("finance.documents.extract.total_expenses"), lt("finance.documents.extract.total_operating_expenses_operating_expenses_")),
    (lt("finance.documents.extract.net_profit"), lt("finance.documents.extract.net_profit_loss_income_profit_after")),
)


# ------------------------------------------------------------------ helpers


def money_value(text: Any) -> Decimal | None:
    """Parse an amount; None if blank. Raises ValueError if present but unreadable."""
    raw = cell_text(text)
    if not raw or raw in {"-", "--"}:
        return None
    return Decimal(parse_amount(raw)) / 100


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValidationError(tr("finance.documents.extract.the_file_s_text_encoding_is"))


def _grid(extension: str, data: bytes) -> list[list[Any]]:
    if extension == ".csv":
        text = _decode(data)
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","
        return [row for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
    try:
        frame = pd.read_excel(io.BytesIO(data), header=None, dtype=object, engine="openpyxl")
    except Exception:
        raise ValidationError(tr("finance.documents.extract.this_excel_file_could_not_be")) from None
    return frame.where(pd.notna(frame), None).values.tolist()


def _is_blank_row(row: Sequence[Any]) -> bool:
    return all(not cell_text(c) for c in row)


def _find_header(grid: list[list[Any]]) -> int:
    """Index of the header row: the first row (within 40) naming a date and an amount-like column."""
    amount_words = set(FIELDS["debit"]) | set(FIELDS["credit"]) | set(FIELDS["amount"]) | set(FIELDS["balance"])
    for index, row in enumerate(grid[:40]):
        keys = {normalise_key(cell_text(c)) for c in row}
        if keys & {normalise_key(d) for d in FIELDS["date"]} and keys & {normalise_key(a) for a in amount_words}:
            return index
    for index, row in enumerate(grid[:40]):
        if not _is_blank_row(row):
            return index
    raise ValidationError(tr("finance.documents.extract.no_data_was_found_in_the"))


def guess_mapping(columns: Sequence[str]) -> dict[str, str | None]:
    normalised = {c: normalise_key(c) for c in columns}
    used: set[str] = set()
    mapping: dict[str, str | None] = {}
    for exact in (True, False):
        for field, synonyms in FIELDS.items():
            if mapping.get(field):
                continue
            for synonym in synonyms:
                key = normalise_key(synonym)
                if not exact and len(key) < 4:
                    continue
                match = next((c for c in columns if c not in used and (normalised[c] == key if exact else key in normalised[c])), None)
                if match:
                    mapping[field] = match
                    used.add(match)
                    break
    return {field: mapping.get(field) for field in FIELDS}


def detect_currency(text: str) -> str | None:
    lower = text.lower()
    counts = {code: sum(len(re.findall(p, lower)) for p in patterns) for code, patterns in _CURRENCY_MARKERS.items()}
    found = {code: n for code, n in counts.items() if n}
    if not found:
        return None
    return max(found, key=found.get) if len(found) == 1 or max(found.values()) >= 3 * sorted(found.values())[-2] else tr("finance.documents.extract.mixed")


def token_value(raw: str) -> Decimal | None:
    """Amount token to Decimal. Accounting brackets mean negative: (1,200.00) = -1200."""
    raw = raw.strip()
    negative = raw.startswith("(")
    try:
        value = money_value(raw.strip("()"))
    except ValueError:
        return None
    return -abs(value) if (value is not None and negative) else value


def _balance_with_sign(amount_text: str, suffix: str | None) -> Decimal | None:
    value = token_value(amount_text)
    if value is not None and suffix and suffix.lower() == "dr":
        value = -abs(value)
    return value


def _period_from_text(text: str, date_format: DateFormat) -> tuple[date | None, date | None]:
    m = _PERIOD.search(text)
    if not m:
        return None, None
    try:
        return parse_date(m.group("a"), date_format), parse_date(m.group("b"), date_format)
    except ValueError:
        return None, None


def reported_figures(lines: Sequence[str]) -> list[ReportedFigure]:
    found: dict[str, ReportedFigure] = {}
    for line in lines:
        text = clean_text(line)
        lower = text.lower()
        amounts = _AMOUNT_TOKEN.findall(text)
        if not amounts:
            continue
        for label, pattern in _PNL_LINES:
            if label not in found and re.search(pattern, lower):
                value = token_value(amounts[-1][0])
                if value is None:
                    continue
                if "loss" in lower and value > 0 and label in ("Net profit", "Gross profit"):
                    value = -value
                found[label] = ReportedFigure(label, value, text[:160])
    return list(found.values())


# ------------------------------------------------------------------ tables


def _direction_from_indicator(value: str) -> tuple[Direction, TransactionType | None]:
    key = normalise_key(value)
    if key in {"dr", "debit", "withdrawal", "d", "db", "out", "paid out"}:
        return Direction.OUT, None
    if key in {"cr", "credit", "deposit", "c", "in", "paid in"}:
        return Direction.IN, None
    stated = TransactionType.parse(value)
    if stated and stated.cash_direction:
        return Direction(stated.cash_direction), stated
    return Direction.UNKNOWN, stated


def records_from_table(rows: list[dict[str, Any]], mapping: dict[str, str | None], first_row_number: int) -> list[ExtractedRecord]:
    def get(row: dict[str, Any], field: str) -> str:
        column = mapping.get(field)
        return cell_text(row.get(column)) if column else ""

    # If the amount column contains any negative values, the file uses a sign convention:
    # negative = money out, positive = money in.
    signed_convention = False
    if mapping.get("amount") and not mapping.get("indicator"):
        for row in rows:
            try:
                value = money_value(get(row, "amount"))
            except ValueError:
                continue
            if value is not None and value < 0:
                signed_convention = True
                break

    records: list[ExtractedRecord] = []
    for offset, row in enumerate(rows):
        ref = tr("finance.documents.extract.row", value=first_row_number + offset)
        flags: list[str] = []
        description = get(row, "description")
        amount: Decimal | None = None
        direction = Direction.UNKNOWN
        stated: TransactionType | None = None

        def read(field: str) -> Decimal | None:
            raw = get(row, field)
            try:
                return money_value(raw)
            except ValueError:
                flags.append(tr("finance.documents.extract.is_not_a_number", capitalize=field.capitalize(), raw=raw))
                return None

        debit, credit = read("debit"), read("credit")
        debit = abs(debit) if debit else None
        credit = abs(credit) if credit else None
        if debit and credit:
            flags.append(tr("finance.documents.extract.this_row_has_both_a_debit"))
        elif debit:
            amount, direction = debit, Direction.OUT
        elif credit:
            amount, direction = credit, Direction.IN

        if amount is None and not (debit and credit):
            signed = read("amount")
            indicator = get(row, "indicator")
            if signed is not None:
                amount = abs(signed)
                if indicator:
                    direction, stated = _direction_from_indicator(indicator)
                    if direction is Direction.UNKNOWN:
                        flags.append(tr("finance.documents.extract.does_not_say_whether_money_came", indicator=indicator))
                elif signed < 0:
                    direction = Direction.OUT
                elif signed_convention:
                    direction = Direction.IN
                else:
                    flags.append(tr("finance.documents.extract.no_debit_credit_information_choose_money"))
                if signed == 0:
                    amount = None
        balance = read("balance")
        currency = get(row, "currency").upper() or None
        is_balance_row = bool(_BALANCE_ROW.search(description)) and not get(row, "date")
        is_balance_row = is_balance_row or bool(re.fullmatch(r"\s*(opening|closing) balance.*", description, re.IGNORECASE))
        if amount is None and not is_balance_row and not flags:
            flags.append(tr("finance.documents.extract.no_amount_found_on_this_row"))
        records.append(
            ExtractedRecord(
                ref=ref, date_text=get(row, "date"), description=description, amount=amount, direction=direction,
                balance=balance, currency=currency, category=get(row, "category"), counterparty=get(row, "counterparty"),
                reference=get(row, "reference"), stated_type=stated, flags=flags, is_balance_row=is_balance_row,
            )
        )  # fmt: skip
    return records


# ------------------------------------------------------------------ PDF text


def records_from_text(pages: Sequence[str], opening: Decimal | None) -> list[ExtractedRecord]:
    records: list[ExtractedRecord] = []
    previous_balance = opening
    debit_first = True
    continuation_budget = 0
    for page_no, page in enumerate(pages, start=1):
        for line_no, line in enumerate(page.splitlines(), start=1):
            lower = line.lower()
            if ("withdrawal" in lower or "debit" in lower) and ("deposit" in lower or "credit" in lower) and "balance" in lower:
                w = min(i for i in (lower.find("withdrawal"), lower.find("debit")) if i >= 0)
                d = min(i for i in (lower.find("deposit"), lower.find("credit")) if i >= 0)
                debit_first = w < d
                continue
            match = _LINE_START.match(line)
            trailing = _TRAILING_AMOUNTS.search(match.group("rest")) if match else None
            if not match or not trailing or _BALANCE_ROW.search(line):
                if (records and continuation_budget > 0 and line.strip() and not _AMOUNT_TOKEN.search(line)
                        and not _SKIP_LINE.match(line) and not _BALANCE_ROW.search(line)):  # fmt: skip
                    records[-1].description = f"{records[-1].description} {clean_text(line)}".strip()
                    continuation_budget -= 1
                continue

            tokens = [(t[0], t[1]) for t in _AMOUNT_TOKEN.findall(trailing.group(1))]
            description = clean_text(match.group("rest")[: trailing.start()])
            flags: list[str] = []
            amount: Decimal | None = None
            direction = Direction.UNKNOWN
            balance: Decimal | None = None

            def value(token: tuple[str, str]) -> Decimal | None:
                v = token_value(token[0])
                return abs(v) if v is not None else None

            if len(tokens) >= 3:
                first, second, balance = value(tokens[0]), value(tokens[1]), _balance_with_sign(*tokens[2])
                debit, credit = (first, second) if debit_first else (second, first)
                if debit and credit:
                    flags.append(tr("finance.documents.extract.both_a_withdrawal_and_a_deposit"))
                elif debit:
                    amount, direction = debit, Direction.OUT
                elif credit:
                    amount, direction = credit, Direction.IN
            elif len(tokens) == 2:
                amount, balance = value(tokens[0]), _balance_with_sign(*tokens[1])
                if tokens[0][1]:
                    direction = Direction.OUT if tokens[0][1].lower() == "dr" else Direction.IN
            else:
                amount = value(tokens[0])
                if tokens[0][1]:
                    direction = Direction.OUT if tokens[0][1].lower() == "dr" else Direction.IN
                else:
                    flags.append(tr("finance.documents.extract.only_one_amount_on_this_line"))

            if balance is not None and previous_balance is not None and amount:
                delta = balance - previous_balance
                inferred = Direction.IN if delta == amount else Direction.OUT if delta == -amount else None
                if inferred is None:
                    flags.append(tr("finance.documents.extract.the_balance_change_does_not_match"))
                elif direction is Direction.UNKNOWN:
                    direction = inferred
                elif direction is not inferred:
                    flags.append(tr("finance.documents.extract.the_running_balance_suggests_the_opposite"))
            elif direction is Direction.UNKNOWN and amount and balance is not None:
                flags.append(tr("finance.documents.extract.direction_could_not_be_confirmed_from"))
            if balance is not None:
                previous_balance = balance

            records.append(ExtractedRecord(tr("finance.documents.extract.page_line", page_no=page_no, line_no=line_no), match.group("date"), description, amount,
                                           direction, balance, flags=flags))  # fmt: skip
            continuation_budget = 2
    return records


# ------------------------------------------------------------------ entry point


def extract_document(
    file_name: str,
    data: bytes,
    *,
    mapping: dict[str, str | None] | None = None,
    date_format: DateFormat = DateFormat.DAY_FIRST,
    doc_type: DocumentType | None = None,
) -> ExtractedDocument:
    extension = validate_upload(file_name, data)
    sha = hashlib.sha256(data).hexdigest()
    warnings: list[str] = []

    if extension == ".pdf":
        pages = read_pdf_text(data)
        text = "\n".join(pages)
        header_line = next((ln for ln in text.splitlines() if "balance" in ln.lower() and "date" in ln.lower()), "")
        detected, confidence, reasons = classify(re.split(r"\s{2,}", header_line.strip()), text)
        kind = doc_type or detected
        opening_m, closing_m = _OPENING.search(text), _CLOSING.search(text)
        opening = _balance_with_sign(opening_m.group("amt"), opening_m.group("s")) if opening_m else None
        closing = _balance_with_sign(closing_m.group("amt"), closing_m.group("s")) if closing_m else None
        records = records_from_text(pages, opening) if kind.has_transactions else []
        document = ExtractedDocument(
            file_name, sha, len(data), extension, kind, confidence if doc_type is None else "chosen by you", reasons,
            "pdf_text", records, reported_figures(text.splitlines()), page_count=len(pages),
            opening_balance=opening, closing_balance=closing, text_excerpt=text[:EXCERPT_CHARS],
        )  # fmt: skip
        if kind.has_transactions and not records:
            warnings.append(tr("finance.documents.extract.no_transaction_lines_could_be_read"))  # fmt: skip
    else:
        grid = _grid(extension, data)
        if len(grid) > MAX_ROWS:
            raise ValidationError(tr("finance.documents.extract.the_file_has_more_than_rows", MAX_ROWS=MAX_ROWS))
        header_index = _find_header(grid)
        header = [cell_text(c) or tr("finance.documents.extract.column", value=i + 1) for i, c in enumerate(grid[header_index])]
        preamble = "\n".join(" ".join(cell_text(c) for c in row if cell_text(c)) for row in grid[:header_index])
        body = [r for r in grid[header_index + 1 :] if not _is_blank_row(r)]
        first_row_number = header_index + 2
        rows = [dict(zip(header, list(r) + [None] * (len(header) - len(r)), strict=False)) for r in body]
        sample_text = "\n".join(" ".join(cell_text(c) for c in r if cell_text(c)) for r in body[:60])
        text = f"{preamble}\n{' '.join(header)}\n{sample_text}"
        detected, confidence, reasons = classify(header, text)
        kind = doc_type or detected
        mapping = mapping or guess_mapping(header)
        records = records_from_table(rows, mapping, first_row_number) if kind.has_transactions else []
        lines = [preamble, *(" ".join(cell_text(c) for c in r if cell_text(c)) for r in body)]
        opening_m, closing_m = _OPENING.search(preamble + "\n" + text), _CLOSING.search(preamble + "\n" + sample_text)
        opening = _balance_with_sign(opening_m.group("amt"), opening_m.group("s")) if opening_m else None
        closing = _balance_with_sign(closing_m.group("amt"), closing_m.group("s")) if closing_m else None
        for r in records:
            if r.is_balance_row:
                value = r.balance if r.balance is not None else r.amount
                if value is not None and re.search(r"opening|b/?f|brought", r.description, re.IGNORECASE):
                    opening = value
                elif value is not None:
                    closing = value
        document = ExtractedDocument(
            file_name, sha, len(data), extension, kind, confidence if doc_type is None else "chosen by you", reasons,
            "table", records, reported_figures(lines), opening_balance=opening, closing_balance=closing,
            text_excerpt=text[:EXCERPT_CHARS], column_mapping=mapping, columns=header,
        )  # fmt: skip
        if kind.has_transactions:
            if not mapping.get("date"):
                warnings.append(tr("finance.documents.extract.no_date_column_was_found_choose"))
            if not any(mapping.get(f) for f in ("debit", "credit", "amount")):
                warnings.append(tr("finance.documents.extract.no_amount_debit_or_credit_column"))

    # Currency: an explicit currency column wins, then the document's own markers.
    column_currencies = {r.currency for r in document.records if r.currency}
    if len(column_currencies) == 1:
        document.currency, document.currency_source = column_currencies.pop(), "currency column"
    elif len(column_currencies) > 1:
        document.currency, document.currency_source = tr("finance.documents.extract.mixed"), "currency column has several currencies"
    else:
        found = detect_currency(text)
        document.currency, document.currency_source = (found, "symbols and codes in the document") if found else (None, "not stated")

    start, end = _period_from_text(text, date_format)
    if start and end:
        document.period_start, document.period_end, document.period_source = start, end, "stated in the document"
    else:
        dates = []
        for r in document.transaction_records:
            try:
                dates.append(parse_date(r.date_text, date_format))
            except ValueError:
                continue
        if dates:
            document.period_start, document.period_end, document.period_source = min(dates), max(dates), "from transaction dates"

    if kind is DocumentType.PROFIT_AND_LOSS:
        warnings.append(tr("finance.documents.extract.a_profit_and_loss_statement_reports"))  # fmt: skip
    if kind is DocumentType.SALES_REPORT:
        warnings.append(tr("finance.documents.extract.sales_reports_describe_sales_bank_statements"))  # fmt: skip
    if kind is DocumentType.OTHER:
        warnings.append(tr("finance.documents.extract.forqen_could_not_tell_what_kind"))
    document.warnings = warnings
    return document
