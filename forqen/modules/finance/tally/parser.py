"""Reads a Tally XML export safely, with the standard library only.

Any DTD is refused, so no entity can be expanded and nothing external can be fetched: expat stops at the first declaration. The file is
decoded and fed in chunks, and only one record is held at a time, under limits on size, elements, depth and the length of a value. UTF-16
and UTF-8 are both read, and the control characters Tally exports often contain, raw or as references such as &#4;, are removed first.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import codecs
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.parsers import expat

from forqen.errors import ValidationError
from forqen.models.money import round_half_up

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_ELEMENTS = 5_000_000
MAX_DEPTH = 40
MAX_VALUE_CHARS = 20_000
MAX_RECORD_ELEMENTS = 200_000
CHUNK = 64 * 1024

_RAW_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_CHAR_REFERENCE = re.compile(r"&#(x[0-9a-fA-F]+|[0-9]+);")
_RECORDS = {lt("finance.tally.parser.group"), lt("finance.tally.parser.ledger"), lt("finance.tally.parser.stockitem"), lt("finance.tally.parser.vouchertype"), lt("finance.tally.parser.voucher"), lt("finance.tally.parser.svfromdate")}
_ENTRY_TAGS = {lt("finance.tally.parser.allledgerentries_list"), lt("finance.tally.parser.ledgerentries_list")}
_ITEM_TAGS = {lt("finance.tally.parser.allinventoryentries_list"), lt("finance.tally.parser.inventoryentries_list")}


@dataclass(frozen=True)
class OpeningBill:
    """One bill outstanding at the start of the period, from the ledger's bill wise details."""

    name: str
    day: date | None
    credit_days: int | None
    amount_paise: int  # Tally's sign: negative is a debit


@dataclass(frozen=True)
class Ledger:
    name: str
    parent: str
    gstin: str = ""
    state: str = ""
    opening_paise: int = 0  # Tally's sign: negative is a debit
    opening_bills: tuple[OpeningBill, ...] = ()
    problem: str = ""  # an opening balance that could not be read


@dataclass(frozen=True)
class StockItem:
    name: str
    unit: str = ""
    hsn: str = ""


@dataclass(frozen=True)
class BillAllocation:
    name: str
    bill_type: str
    amount_paise: int  # positive whichever way it runs


@dataclass(frozen=True)
class Entry:
    ledger: str
    amount_paise: int  # Tally's sign: negative is a debit, positive a credit
    bills: tuple[BillAllocation, ...] = ()


@dataclass(frozen=True)
class Item:
    name: str
    quantity: Decimal | None
    unit: str
    rate_paise: int | None
    amount_paise: int  # positive


@dataclass(frozen=True)
class Voucher:
    key: str  # Tally's own identifier: GUID, else REMOTEID, else type, number and date
    type_name: str
    number: str
    day: date | None
    party: str = ""
    reference: str = ""
    narration: str = ""
    cancelled: bool = False  # cancelled, optional or deleted in Tally: not a real entry
    entries: tuple[Entry, ...] = ()
    items: tuple[Item, ...] = ()
    problem: str = ""  # an amount or date that could not be read


@dataclass
class TallyFile:
    groups: dict[str, str] = field(default_factory=dict)  # group -> its parent
    voucher_types: dict[str, str] = field(default_factory=dict)  # voucher type -> its parent
    ledgers: dict[str, Ledger] = field(default_factory=dict)
    stock_items: dict[str, StockItem] = field(default_factory=dict)
    vouchers: list[Voucher] = field(default_factory=list)
    encoding: str = "utf-8"
    characters_removed: int = 0
    period_start: date | None = None


@dataclass
class _Node:
    tag: str
    attrs: dict[str, str]
    text: list[str] = field(default_factory=list)
    children: list[_Node] = field(default_factory=list)

    def value(self, tag: str) -> str:
        for child in self.children:
            if child.tag == tag:
                return "".join(child.text).strip()
        return ""

    def all(self, tags: set[str]) -> Iterator[_Node]:
        return (c for c in self.children if c.tag in tags)


def _encoding_of(head: bytes) -> tuple[str, int]:
    if head.startswith(codecs.BOM_UTF8):
        return "utf-8", 3
    if head.startswith(codecs.BOM_UTF16_LE):
        return "utf-16-le", 2
    if head.startswith(codecs.BOM_UTF16_BE):
        return "utf-16-be", 2
    if len(head) >= 4 and head[1] == 0 and head[3] == 0:  # Tally's exports can be UTF-16 with no mark
        return "utf-16-le", 0
    if len(head) >= 4 and head[0] == 0 and head[2] == 0:
        return "utf-16-be", 0
    return "utf-8", 0


def _chunks(data: bytes) -> Iterator[bytes]:
    for start in range(0, len(data), CHUNK):
        yield data[start:start + CHUNK]


def _clean_text(pieces: Iterable[str], file: TallyFile) -> Iterator[str]:
    """Without the control characters XML cannot hold, raw or as references. A reference may fall across two pieces, so an unfinished one waits."""
    pending = ""

    def drop(match: re.Match) -> str:
        try:
            number = int(match[1][1:], 16) if match[1][0] == "x" else int(match[1])
        except ValueError:
            number = 0
        if number in (9, 10, 13) or 32 <= number <= 0xD7FF or 0xE000 <= number <= 0xFFFD or 0x10000 <= number <= 0x10FFFF:
            return match[0]
        file.characters_removed += 1
        return ""

    for piece in pieces:
        text = pending + piece
        cut = text.rfind("&", max(0, len(text) - 12))
        pending, text = (text[cut:], text[:cut]) if cut >= 0 and ";" not in text[cut:] else ("", text)
        text, removed = _RAW_CONTROL.subn("", text)
        file.characters_removed += removed
        yield _CHAR_REFERENCE.sub(drop, text)
    if pending:
        yield pending


def _refuse_dtd(*_: Any) -> None:
    raise ValidationError(tr("finance.tally.parser.this_file_declares_a_dtd_or"))


def parse_tally(data: bytes) -> TallyFile:
    """Everything the file holds, or ValidationError saying why it cannot be read. Nothing is fetched and nothing is expanded."""
    if not data.strip():
        raise ValidationError(tr("finance.tally.parser.this_file_is_empty"))
    if len(data) > MAX_FILE_BYTES:
        raise ValidationError(tr("finance.tally.parser.this_file_is_larger_than_the", value=MAX_FILE_BYTES // (1024 * 1024)))
    file = TallyFile()
    file.encoding, skip = _encoding_of(data[:4])
    decoder = codecs.getincrementaldecoder(file.encoding)(errors="replace")
    parser = expat.ParserCreate("utf-8")  # already decoded here, whatever the file's own declaration says
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = _refuse_dtd
    parser.EntityDeclHandler = _refuse_dtd
    parser.NotationDeclHandler = _refuse_dtd
    parser.ExternalEntityRefHandler = _refuse_dtd
    parser.buffer_text = True
    stack: list[_Node] = []
    counts = {"elements": 0, "depth": 0, "record": 0}

    def start(tag: str, attrs: dict[str, str]) -> None:
        counts["elements"] += 1
        counts["depth"] += 1
        if counts["elements"] > MAX_ELEMENTS or counts["depth"] > MAX_DEPTH:
            raise ValidationError(tr("finance.tally.parser.this_file_has_more_elements_or"))
        if stack or tag in _RECORDS:
            counts["record"] = counts["record"] + 1 if stack else 1
            if counts["record"] > MAX_RECORD_ELEMENTS:
                raise ValidationError(tr("finance.tally.parser.one_record_in_this_file_is"))
            node = _Node(tag, dict(attrs))
            if stack:
                stack[-1].children.append(node)
            stack.append(node)

    def end(_tag: str) -> None:
        counts["depth"] -= 1
        if stack:
            node = stack.pop()
            if not stack:
                _take(node, file)  # the record is converted and let go, so a large file holds one at a time

    def characters(text: str) -> None:
        if stack and sum(map(len, stack[-1].text)) + len(text) <= MAX_VALUE_CHARS:
            stack[-1].text.append(text)

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = characters

    def decoded() -> Iterator[str]:
        for chunk in _chunks(data[skip:]):
            yield decoder.decode(chunk)
        yield decoder.decode(b"", final=True)

    try:
        for text in _clean_text(decoded(), file):
            parser.Parse(text.encode("utf-8"), False)
        parser.Parse(b"", True)
    except expat.ExpatError as exc:
        raise ValidationError(tr("finance.tally.parser.this_is_not_a_readable_xml", messages=expat.errors.messages[exc.code], lineno=exc.lineno)) from None
    if not (file.vouchers or file.ledgers or file.stock_items or file.groups):
        raise ValidationError(tr("finance.tally.parser.no_tally_masters_or_vouchers_were"))
    return file


def _name(node: _Node) -> str:
    return " ".join((node.attrs.get("NAME") or node.value(tr("finance.tally.parser.name")) or next((c.value(tr("finance.tally.parser.name")) for c in node.children if c.tag == "NAME.LIST"), "")).split())


def _take(node: _Node, file: TallyFile) -> None:
    name = _name(node)
    if node.tag == "VOUCHER":
        file.vouchers.append(_voucher(node))
    elif node.tag == "SVFROMDATE":
        file.period_start = _day("".join(node.text).strip())
    elif not name:
        return
    elif node.tag == "GROUP":
        file.groups[name] = _spaced(node.value(tr("finance.tally.parser.parent")))
    elif node.tag == "VOUCHERTYPE":
        file.voucher_types[name] = _spaced(node.value(tr("finance.tally.parser.parent")))
    elif node.tag == "LEDGER":
        opening, bills, problem = _opening(node)
        file.ledgers[name] = Ledger(name, _spaced(node.value(tr("finance.tally.parser.parent"))), (node.value(tr("finance.tally.parser.partygstin")) or node.value(tr("finance.tally.parser.gstin")) or "").upper(), _spaced(node.value(tr("finance.tally.parser.ledstatename"))), opening, bills, problem)
    elif node.tag == "STOCKITEM":
        hsn = node.value(tr("finance.tally.parser.hsncode")) or node.value(tr("finance.tally.parser.gsthsncode")) or next((c.value(tr("finance.tally.parser.hsncode")) for c in node.all({tr("finance.tally.parser.gstdetails_list"), tr("finance.tally.parser.hsndetails_list")}) if c.value(tr("finance.tally.parser.hsncode"))), "")
        file.stock_items[name] = StockItem(name, _spaced(node.value(tr("finance.tally.parser.baseunits"))), hsn)


def _day(text: str) -> date | None:
    try:
        return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    except ValueError:
        return None


def _opening(node: _Node) -> tuple[int, tuple[OpeningBill, ...], str]:
    """A ledger's opening balance and, where Tally keeps them, the bills that make it up."""
    try:
        total = paise(node.value(tr("finance.tally.parser.openingbalance")) or "0")
        bills = []
        for b in node.all({tr("finance.tally.parser.billallocations_list")}):
            days = re.match(r"\s*([0-9]+)", b.value("BILLCREDITPERIOD"))
            bills.append(OpeningBill(_spaced(b.value(tr("finance.tally.parser.name"))), _day(b.value(tr("finance.tally.parser.billdate"))), int(days[1]) if days else None, paise(b.value(tr("finance.tally.parser.openingbalance")) or "0")))
    except ValueError as exc:
        return 0, (), tr("finance.tally.parser.the_opening_balance_could_not_be", exc=exc)
    return total, tuple(bills), ""


def _spaced(text: str) -> str:
    return " ".join(text.split())


def paise(text: str) -> int:
    """Tally's amount, in paise. ValueError for anything else, such as a foreign currency written out."""
    try:
        rupees = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        raise ValueError(text) from None
    if not rupees.is_finite():
        raise ValueError(text)
    return int(round_half_up(rupees * 100))


def _quantity(text: str) -> tuple[Decimal | None, str]:
    match = re.match(r"\s*(-?[0-9][0-9,]*(?:\.[0-9]+)?)\s*([^\s=]*)", text or "")
    return (abs(Decimal(match[1].replace(",", ""))), match[2]) if match else (None, "")


def _rate(text: str) -> int | None:
    match = re.match(r"\s*(-?[0-9][0-9,]*(?:\.[0-9]+)?)", text or "")
    return abs(paise(match[1])) if match else None


def _entry(node: _Node) -> Entry:
    bills = tuple(BillAllocation(_spaced(b.value(tr("finance.tally.parser.name"))), _spaced(b.value(tr("finance.tally.parser.billtype"))), abs(paise(b.value(tr("finance.tally.parser.amount")) or "0"))) for b in node.all({tr("finance.tally.parser.billallocations_list")}))
    return Entry(_spaced(node.value(tr("finance.tally.parser.ledgername"))), paise(node.value(tr("finance.tally.parser.amount")) or "0"), bills)


def _voucher(node: _Node) -> Voucher:
    type_name = _spaced(node.value(tr("finance.tally.parser.vouchertypename")) or node.attrs.get("VCHTYPE", ""))
    number = _spaced(node.value(tr("finance.tally.parser.vouchernumber")))
    raw_day = node.value(tr("finance.tally.parser.date"))
    entries, items, problem, day = [], [], "", None
    try:
        day = date(int(raw_day[:4]), int(raw_day[4:6]), int(raw_day[6:8]))
    except ValueError:
        problem = tr("finance.tally.parser.the_date_could_not_be_read", raw_day=raw_day)
    key = node.value(tr("finance.tally.parser.guid")) or node.attrs.get("REMOTEID") or f"{type_name}|{number}|{raw_day}"
    try:
        entries = [_entry(e) for e in node.all(_ENTRY_TAGS)]
        for item in node.all(_ITEM_TAGS):
            quantity, unit = _quantity(item.value(tr("finance.tally.parser.billedqty")) or item.value(tr("finance.tally.parser.actualqty")))
            items.append(Item(_spaced(item.value(tr("finance.tally.parser.stockitemname"))), quantity, unit, _rate(item.value(tr("finance.tally.parser.rate"))), abs(paise(item.value(tr("finance.tally.parser.amount")) or "0"))))
            entries += [_entry(a) for a in item.all({tr("finance.tally.parser.accountingallocations_list")})]  # an invoice keeps its sales or purchase ledger here
    except ValueError as exc:
        problem = tr("finance.tally.parser.the_amount_could_not_be_read", exc=exc)
    flags = (node.value(tr("finance.tally.parser.iscancelled")), node.value(tr("finance.tally.parser.isoptional")), node.value(tr("finance.tally.parser.isdeleted")))
    return Voucher(key, type_name, number, day, _spaced(node.value(tr("finance.tally.parser.partyledgername")) or node.value(tr("finance.tally.parser.partyname"))), _spaced(node.value(tr("finance.tally.parser.reference"))), _spaced(node.value(tr("finance.tally.parser.narration")))[:500],
                   any(f.lower() == "yes" for f in flags), tuple(entries), tuple(items), problem)  # fmt: skip


__all__ = ["MAX_FILE_BYTES", "BillAllocation", "Entry", "Item", "Ledger", "OpeningBill", "StockItem", "TallyFile", "Voucher", "paise", "parse_tally"]
