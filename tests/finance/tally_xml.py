"""Synthetic Tally style XML built here from the trader sample's kind of records. Never real data, and no GSTIN but the published example."""

from __future__ import annotations

GROUPS = {"Wholesale Debtors": "Sundry Debtors", "Local Suppliers": "Sundry Creditors"}
LEDGERS = {
    "Kiran Stores": "Wholesale Debtors", "Sharma Traders": "Sundry Debtors", "Om Wholesale": "Local Suppliers", "HDFC Current": "Bank Accounts", "Cash": "Cash-in-Hand",
    "Sales Account": "Sales Accounts", "Purchase Account": "Purchase Accounts", "CGST": "Duties &amp; Taxes", "SGST": "Duties &amp; Taxes", "IGST": "Duties &amp; Taxes", "Round Off": "Indirect Expenses",
    "Shop Rent": "Indirect Expenses", "Interest Received": "Indirect Incomes", "Owner Capital": "Capital Account", "Depreciation": "Indirect Expenses", "Furniture": "Fixed Assets",
}  # fmt: skip
STOCK = {"LED panel 18W": ("Nos", "9405"), "Copper wire 2.5": ("Roll", "8544")}


def _money(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    return f"{sign}{abs(paise) // 100}.{abs(paise) % 100:02d}"


def entry(ledger: str, paise: int, bills: tuple = ()) -> str:
    allocations = "".join(f"<BILLALLOCATIONS.LIST><NAME>{n}</NAME><BILLTYPE>{t}</BILLTYPE><AMOUNT>{_money(a)}</AMOUNT></BILLALLOCATIONS.LIST>" for n, t, a in bills)
    return f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{ledger}</LEDGERNAME><ISDEEMEDPOSITIVE>{'Yes' if paise < 0 else 'No'}</ISDEEMEDPOSITIVE><AMOUNT>{_money(paise)}</AMOUNT>{allocations}</ALLLEDGERENTRIES.LIST>"


def item(name: str, quantity: int, rate: int, ledger: str, sign: int) -> str:
    amount = quantity * rate * sign
    return (f"<ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>{name}</STOCKITEMNAME><RATE>{_money(rate)}/Nos</RATE><AMOUNT>{_money(amount)}</AMOUNT><ACTUALQTY> {quantity} Nos</ACTUALQTY><BILLEDQTY> {quantity} Nos</BILLEDQTY>"
            f"<ACCOUNTINGALLOCATIONS.LIST><LEDGERNAME>{ledger}</LEDGERNAME><AMOUNT>{_money(amount)}</AMOUNT></ACCOUNTINGALLOCATIONS.LIST></ALLINVENTORYENTRIES.LIST>")  # fmt: skip


def voucher(guid: str, kind: str, number: str, day: str, party: str, body: str, *, reference: str = "", narration: str = "", cancelled: bool = False) -> str:
    return (f'<TALLYMESSAGE><VOUCHER VCHTYPE="{kind}" ACTION="Create"><DATE>{day}</DATE><GUID>{guid}</GUID><VOUCHERTYPENAME>{kind}</VOUCHERTYPENAME><VOUCHERNUMBER>{number}</VOUCHERNUMBER>'
            f"<PARTYLEDGERNAME>{party}</PARTYLEDGERNAME><REFERENCE>{reference}</REFERENCE><NARRATION>{narration}</NARRATION><ISCANCELLED>{'Yes' if cancelled else 'No'}</ISCANCELLED>{body}</VOUCHER></TALLYMESSAGE>")  # fmt: skip


def masters() -> str:
    out = [f'<TALLYMESSAGE><GROUP NAME="{g}"><PARENT>{p}</PARENT></GROUP></TALLYMESSAGE>' for g, p in GROUPS.items()]
    out += [f'<TALLYMESSAGE><LEDGER NAME="{n}"><PARENT>{p}</PARENT></LEDGER></TALLYMESSAGE>' for n, p in LEDGERS.items()]
    out += [f'<TALLYMESSAGE><STOCKITEM NAME="{n}"><BASEUNITS>{u}</BASEUNITS><HSNCODE>{h}</HSNCODE></STOCKITEM></TALLYMESSAGE>' for n, (u, h) in STOCK.items()]
    out.append('<TALLYMESSAGE><VOUCHERTYPE NAME="GST Sales"><PARENT>Sales</PARENT></VOUCHERTYPE></TALLYMESSAGE>')
    return "".join(out)


def sale(guid="g-s1", number="S-101", day="20261005", party="Kiran Stores") -> str:
    """1,000 + 90 + 90 = 1,180, with stock, on credit."""
    body = entry(party, -1180_00, ((number, "New Ref", 1180_00),)) + item("LED panel 18W", 10, 100_00, "Sales Account", 1) + entry("CGST", 90_00) + entry("SGST", 90_00)
    return voucher(guid, "GST Sales", number, day, party, body, narration="Sale of panels")


def plain_sale(guid="g-s2", number="S-102", day="20261006") -> str:
    body = entry("Sharma Traders", -500_00) + entry("Sales Account", 500_00)
    return voucher(guid, "Sales", number, day, "Sharma Traders", body)


def cash_sale(guid="g-s3", number="S-103", day="20261007") -> str:
    return voucher(guid, "Sales", number, day, "Cash", entry("Cash", -250_00) + entry("Sales Account", 250_00))


def purchase(guid="g-p1", number="P-1", reference="OW-77", day="20261002") -> str:
    """A rounded bill: 2,000 + 180 + 180 = 2,360.34 rounded down to 2,360, with stock, on credit."""
    body = (entry("Om Wholesale", 2360_00, ((reference, "New Ref", 2360_00),)) + item("Copper wire 2.5", 4, 500_00, "Purchase Account", -1) + entry("CGST", -180_17) + entry("SGST", -180_17) + entry("Round Off", 34 + 0))
    return voucher(guid, "Purchase", number, day, "Om Wholesale", body, reference=reference)


def receipt(guid="g-r1", number="R-1", day="20261012", against="S-101", amount=700_00) -> str:
    body = entry("Kiran Stores", amount, ((against, "Agst Ref", amount),)) + entry("HDFC Current", -amount)
    return voucher(guid, "Receipt", number, day, "Kiran Stores", body)


def receipt_two_bills(guid="g-r2", number="R-2", day="20261013") -> str:
    body = entry("Kiran Stores", 600_00, (("S-101", "Agst Ref", 300_00), ("ON-ACC", "On Account", 300_00))) + entry("HDFC Current", -600_00)
    return voucher(guid, "Receipt", number, day, "Kiran Stores", body)


def payment(guid="g-pay1", number="PV-1", day="20261014", against="OW-77", amount=1000_00) -> str:
    body = entry("Om Wholesale", -amount, ((against, "Agst Ref", amount),)) + entry("HDFC Current", amount)
    return voucher(guid, "Payment", number, day, "Om Wholesale", body)


def rent(guid="g-pay2", number="PV-2", day="20261001") -> str:
    return voucher(guid, "Payment", number, day, "", entry("Shop Rent", -15000_00) + entry("HDFC Current", 15000_00))


def capital(guid="g-r3", number="R-3", day="20261003") -> str:
    return voucher(guid, "Receipt", number, day, "", entry("Owner Capital", 50000_00) + entry("HDFC Current", -50000_00))


def contra(guid="g-c1", number="C-1", day="20261008") -> str:
    return voucher(guid, "Contra", number, day, "", entry("HDFC Current", -2000_00) + entry("Cash", 2000_00))


def credit_note(guid="g-cn1", number="CN-1", day="20261009", against="S-102", amount=100_00) -> str:
    bills = ((against, "Agst Ref", amount),) if against else ()
    body = entry("Sharma Traders", amount, bills) + entry("Sales Account", -amount)
    return voucher(guid, "Credit Note", number, day, "Sharma Traders", body)


def debit_note(guid="g-dn1", number="DN-1", day="20261010", against="OW-77", amount=60_00) -> str:
    bills = ((against, "Agst Ref", amount),) if against else ()
    body = entry("Om Wholesale", -amount, bills) + entry("Purchase Account", amount)
    return voucher(guid, "Debit Note", number, day, "Om Wholesale", body)


def journal(guid="g-j1", number="J-1", day="20261011") -> str:
    return voucher(guid, "Journal", number, day, "", entry("Depreciation", -800_00) + entry("Furniture", 800_00), narration="Depreciation for the month")


def memo(guid="g-m1", number="M-1", day="20261011") -> str:
    return voucher(guid, "Memorandum", number, day, "", entry("Shop Rent", -10_00) + entry("Cash", 10_00))


def cancelled(guid="g-x1", number="S-999", day="20261011") -> str:
    return voucher(guid, "Sales", number, day, "Sharma Traders", entry("Sharma Traders", -99_00) + entry("Sales Account", 99_00), cancelled=True)


def all_vouchers() -> list[str]:
    return [sale(), plain_sale(), cash_sale(), purchase(), receipt(), receipt_two_bills(), payment(), rent(), capital(), contra(), credit_note(), debit_note(), journal(), memo(), cancelled()]


def envelope(*vouchers: str, with_masters: bool = True) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?><ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDATA>'
            + (masters() if with_masters else "") + "".join(vouchers) + "</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")  # fmt: skip


def file_bytes(*vouchers: str, with_masters: bool = True) -> bytes:
    return envelope(*vouchers, with_masters=with_masters).encode("utf-8")


def opening_ledger(name: str, parent: str, opening: int, bills: tuple = ()) -> str:
    """Tally's sign: negative is a debit. Bills are (name, YYYYMMDD or "", "30 Days" or "", amount)."""
    allocations = "".join(f"<BILLALLOCATIONS.LIST><NAME>{n}</NAME><BILLDATE>{d}</BILLDATE><BILLCREDITPERIOD>{c}</BILLCREDITPERIOD><OPENINGBALANCE>{_money(a)}</OPENINGBALANCE></BILLALLOCATIONS.LIST>" for n, d, c, a in bills)
    return f'<TALLYMESSAGE><LEDGER NAME="{name}"><PARENT>{parent}</PARENT><OPENINGBALANCE>{_money(opening)}</OPENINGBALANCE>{allocations}</LEDGER></TALLYMESSAGE>'


def openings() -> list[str]:
    return [opening_ledger("Asha Stores", "Sundry Debtors", -3000_00, (("OLD-1", "20260315", "30 Days", -2000_00),)),
            opening_ledger("Ravi Wholesale", "Sundry Creditors", 1500_00, (("RW-9", "20260320", "", 1500_00),)),
            opening_ledger("SBI Current", "Bank Accounts", -40000_00), opening_ledger("Petty Cash", "Cash-in-Hand", -2500_00)]


def period_header(day: str = "20260401") -> str:
    return f"<TALLYMESSAGE><SVFROMDATE>{day}</SVFROMDATE></TALLYMESSAGE>"
