"""Document ingestion use cases.

Nothing is saved until `import_approved` is called with `confirmed=True`. Optional AI helpers
send document text (interpretation) or descriptions only (categorisation) to the configured
provider; the UI asks for consent first. AI output is validated: values not found in the
document text are flagged and left out by default.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from decimal import Decimal
from typing import Any

from forqen.ai.providers import AIProvider, ChatMessage
from forqen.errors import AIProviderError, ValidationError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from ..importer import DateFormat, ImportPlan, PlannedRow
from ..models import ImportResult, TransactionType
from ..money import format_inr
from ..service import DEMO_BLOCK_MESSAGE, FinanceService
from .extract import extract_document, token_value
from .models import Direction, ExtractedDocument, ExtractedRecord
from .repository import DocumentMeta, DocumentRepository, StoredDocument
from .review import ExistingMovements, ReviewResult, validate_review
from .storage import DocumentStore

logger = logging.getLogger(__name__)

AI_TEXT_LIMIT = 12_000
AI_CATEGORISE_LIMIT = 150

EXTRACT_PROMPT = """You convert the text of a financial document into JSON. Copy values EXACTLY as written in the text.
Never calculate, infer, convert or invent values. If a value is not present or you are unsure, use null.
Return: {"records": [{"date": "<as written>", "description": "<as written>", "amount": "<as written>",
"direction": "in" | "out" | "unknown", "balance": "<as written>" | null}]}
direction: "in" only if the text shows a credit/deposit; "out" only for a debit/withdrawal; otherwise "unknown".
Skip opening/closing balance lines, headers and totals."""

CATEGORISE_PROMPT = """You help classify bank transactions for a small business in India. For each item, choose ONE type
from the allowed list for its direction and a short category (e.g. Rent, Salaries, Product sales, Bank charges).
Loans, transfers between own accounts, owner money, tax payments and refunds must NEVER be classified as Income or
Expense. If you are not sure, use "Uncategorised money in" / "Uncategorised money out".
Allowed for money in: {allowed_in}. Allowed for money out: {allowed_out}.
Return JSON: {{"items": [{{"i": <index>, "type": "<allowed type>", "category": "<category>", "confidence": "high" | "low"}}]}}"""


def _digits(text: str) -> str:
    return re.sub(r"[,\s₹]", "", text or "").lower()


class DocumentService:
    def __init__(self, finance: FinanceService, store: DocumentStore, provider: AIProvider) -> None:
        self._finance = finance
        self._store = store
        self._provider = provider

    @property
    def ai_available(self) -> bool:
        return self._provider.available

    @property
    def ai_label(self) -> str:
        return self._provider.label

    @property
    def ai_is_external(self) -> bool:
        return bool(self._provider.external)

    @staticmethod
    def _repo(ctx: BusinessContext) -> DocumentRepository:
        return ctx.repository(DocumentRepository)

    # ------------------------------------------------------------------ analyse and review

    def analyse(
        self,
        ctx: BusinessContext,
        file_name: str,
        data: bytes,
        *,
        mapping: dict[str, str | None] | None = None,
        date_format: DateFormat = DateFormat.DAY_FIRST,
        doc_type=None,
    ) -> ExtractedDocument:
        ctx.require(Permission.FINANCE_EDIT)
        return extract_document(file_name, data, mapping=mapping, date_format=date_format, doc_type=doc_type)

    def previously_uploaded(self, ctx: BusinessContext, sha256: str) -> StoredDocument | None:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).find(sha256)

    def existing(self, ctx: BusinessContext) -> ExistingMovements:
        fingerprints, movements = self._repo(ctx).existing_movements()
        return ExistingMovements(fingerprints, movements)

    def review(
        self,
        ctx: BusinessContext,
        doc: ExtractedDocument,
        rows: Sequence[Mapping[str, Any]],
        *,
        date_format: DateFormat = DateFormat.DAY_FIRST,
        currency_confirmed: bool = False,
    ) -> ReviewResult:
        ctx.require(Permission.FINANCE_EDIT)
        return validate_review(doc, rows, self.existing(ctx), today=self._finance.today(), date_format=date_format,
                               currency_confirmed=currency_confirmed)  # fmt: skip

    # ------------------------------------------------------------------ import

    def _meta(self, ctx: BusinessContext, doc: ExtractedDocument, data: bytes, reconciliation: str) -> DocumentMeta:
        stored_path = self._store.save(ctx.business.id, doc.sha256, doc.extension, data)
        summary = {
            "type_reasons": doc.type_reasons, "type_confidence": doc.type_confidence, "method": doc.method,
            "records_extracted": len(doc.transaction_records), "money_in": str(doc.total_in), "money_out": str(doc.total_out),
            "reported": [{"label": f.label, "amount": str(f.amount)} for f in doc.reported],
            "period_source": doc.period_source, "currency_source": doc.currency_source,
        }  # fmt: skip
        return DocumentMeta(doc.file_name, doc.sha256, doc.size_bytes, stored_path, doc.doc_type, doc.currency,
                            doc.period_start, doc.period_end, doc.opening_balance, doc.closing_balance, reconciliation,
                            summary)  # fmt: skip

    def import_approved(
        self,
        ctx: BusinessContext,
        doc: ExtractedDocument,
        data: bytes,
        rows: Sequence[Mapping[str, Any]],
        *,
        confirmed: bool,
        date_format: DateFormat = DateFormat.DAY_FIRST,
        currency_confirmed: bool = False,
    ) -> ImportResult:
        ctx.require(Permission.FINANCE_EDIT)
        if self._finance.data_state(ctx).has_demo:
            raise ValidationError(DEMO_BLOCK_MESSAGE)
        if not confirmed:
            raise ValidationError("Confirm that you have reviewed the records before importing.")
        if doc.sha256 != hashlib.sha256(data).hexdigest():
            raise ValidationError("The file changed after it was reviewed. Upload it again.")
        result = self.review(ctx, doc, rows, date_format=date_format, currency_confirmed=currency_confirmed)
        if result.blockers:
            raise ValidationError(result.blockers[0])
        approved = result.approved
        if not approved:
            raise ValidationError("No approved records to import.")
        plan = ImportPlan(doc.file_name, doc.sha256, len(doc.transaction_records), tuple(
            PlannedRow(r.draft, r.fingerprint, None, r.ref, r.original_description[:500]) for r in approved))  # fmt: skip
        meta = self._meta(ctx, doc, data, result.reconciliation.value)
        _, outcome = self._repo(ctx).import_document(meta, plan, user_id=ctx.principal.user.id)
        ctx.audit_log().record(
            "finance.document_imported", user_id=ctx.principal.user.id,
            details=f"Imported {outcome.imported} records from {doc.doc_type.label.lower()} {doc.file_name}"
                    + (f"; skipped {outcome.skipped_already_imported} already imported." if outcome.skipped_already_imported else "."),
        )  # fmt: skip
        return outcome

    def save_reference(self, ctx: BusinessContext, doc: ExtractedDocument, data: bytes) -> int:
        """Keep a summary document (e.g. P&L) and its reported totals, without creating transactions."""
        ctx.require(Permission.FINANCE_EDIT)
        document_id = self._repo(ctx).save_reference_document(self._meta(ctx, doc, data, ""), user_id=ctx.principal.user.id)
        ctx.audit_log().record("finance.document_saved", user_id=ctx.principal.user.id,
                               details=f"Saved {doc.doc_type.label.lower()} {doc.file_name} for reference.")  # fmt: skip
        return document_id

    def latest_bank_balance(self, ctx: BusinessContext) -> StoredDocument | None:
        """The bank statement with the latest period end that reports a closing balance, if any."""
        ctx.require(Permission.FINANCE_VIEW)
        statements = [d for d in self._repo(ctx).list_documents()
                      if d.doc_type.value == "bank_statement" and d.closing_balance_paise is not None and d.records_imported > 0]
        return max(statements, key=lambda d: (d.period_end.isoformat() if d.period_end else d.created_at[:10], d.id), default=None)

    def documents(self, ctx: BusinessContext) -> list[StoredDocument]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).list_documents()

    # ------------------------------------------------------------------ optional AI helpers

    @staticmethod
    def _require_ai(ctx: BusinessContext) -> None:
        if not ctx.business.ai_enabled:
            raise ValidationError("AI is switched off for this business, so no document is sent to an AI provider. The Owner "
                                  "can switch AI on in Settings.")  # fmt: skip

    def ai_extract(self, ctx: BusinessContext, doc: ExtractedDocument) -> ExtractedDocument:
        """Ask the AI to read an ambiguous PDF layout. Every value is checked against the document text."""
        ctx.require(Permission.FINANCE_EDIT)
        self._require_ai(ctx)
        if not doc.text_excerpt.strip():
            raise ValidationError("There is no document text to interpret.")
        text = doc.text_excerpt[:AI_TEXT_LIMIT]
        reply = self._provider.chat([ChatMessage("user", text)], system=EXTRACT_PROMPT, json_mode=True)
        try:
            items = json.loads(reply.text).get("records", [])
            assert isinstance(items, list)
        except (json.JSONDecodeError, AttributeError, AssertionError):
            raise AIProviderError("The AI returned data Forqen could not read. Try again or upload a CSV/Excel export.") from None

        haystack, raw_text = _digits(text), text.lower()
        records: list[ExtractedRecord] = []
        for n, item in enumerate(items[:500], start=1):
            if not isinstance(item, dict):
                continue
            date_text, description = str(item.get("date") or ""), str(item.get("description") or "")
            amount_text, balance_text = str(item.get("amount") or ""), str(item.get("balance") or "")
            flags = ["Extracted by AI: check it against the document."]
            amount = token_value(amount_text) if amount_text else None
            if amount is not None:
                amount = abs(amount)
            if not amount_text or _digits(amount_text) not in haystack:
                flags.append("Not found in the document text: the amount could not be verified.")
            if not date_text or date_text.lower() not in raw_text:
                flags.append("Not found in the document text: the date could not be verified.")
            direction = {"in": Direction.IN, "out": Direction.OUT}.get(str(item.get("direction")).lower(), Direction.UNKNOWN)
            balance = token_value(balance_text) if balance_text and _digits(balance_text) in haystack else None
            records.append(ExtractedRecord(f"AI item {n}", date_text, description, amount, direction, balance,
                                           flags=flags, ai_extracted=True))  # fmt: skip
        logger.info("AI interpreted a document into %d records", len(records))
        return replace(doc, records=records, method="ai", warnings=[
            *doc.warnings, f"{len(records)} record(s) were extracted by {self._provider.label}. Each one is checked against "
            "the document text; anything that could not be verified is left out until you check it."])  # fmt: skip

    def ai_categorise(self, ctx: BusinessContext, doc: ExtractedDocument, rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """Suggest types/categories for unclassified rows. Sends descriptions and direction only (no amounts)."""
        ctx.require(Permission.FINANCE_EDIT)
        self._require_ai(ctx)
        allowed_in = [t.label for t in TransactionType if t.cash_direction == "in"] + [TransactionType.TRANSFER.label]
        allowed_out = [t.label for t in TransactionType if t.cash_direction == "out"] + [TransactionType.TRANSFER.label]
        targets = [r for r in rows if r.get("type") in (TransactionType.UNCATEGORISED_IN.label, TransactionType.UNCATEGORISED_OUT.label)
                   and r.get("direction") in (Direction.IN.label, Direction.OUT.label)][:AI_CATEGORISE_LIMIT]  # fmt: skip
        if not targets:
            return list(rows)
        payload = [{"i": r["index"], "description": str(r["description"])[:120], "direction": r["direction"]} for r in targets]
        reply = self._provider.chat(
            [ChatMessage("user", json.dumps(payload, ensure_ascii=False))],
            system=CATEGORISE_PROMPT.format(allowed_in=", ".join(allowed_in), allowed_out=", ".join(allowed_out)),
            json_mode=True,
        )
        try:
            suggestions = {int(s["i"]): s for s in json.loads(reply.text).get("items", []) if isinstance(s, dict)}
        except (json.JSONDecodeError, AttributeError, KeyError, TypeError, ValueError):
            raise AIProviderError("The AI returned suggestions Forqen could not read. Try again.") from None

        target_indexes = {int(t["index"]) for t in targets}
        updated = []
        for row in rows:
            row = dict(row)
            s = suggestions.get(int(row["index"]))
            allowed = allowed_in if row.get("direction") == Direction.IN.label else allowed_out
            if s and int(row["index"]) in target_indexes and s.get("type") in allowed:
                row["type"] = s["type"]
                row["category"] = str(s.get("category") or row.get("category"))[:60]
                row["proposed_type"] = s["type"]
                row["certain"] = False
                row["proposal"] = f"AI suggestion ({s.get('confidence', 'low')} confidence)"
            updated.append(row)
        return updated

    @staticmethod
    def describe_amount(value: Decimal | None) -> str:
        return "—" if value is None else format_inr(int(value * 100), decimals=2)


def figures_from_documents(documents: Sequence[StoredDocument]) -> list[dict[str, Any]]:
    """Reported totals (e.g. from P&L statements), labelled as reported — not reconciled with transactions."""
    out = []
    for d in documents:
        for item in d.summary.get("reported", []):
            out.append({"document": d.file_name, "type": d.doc_type.label, "line": item["label"],
                        "amount": format_inr(int(Decimal(item["amount"]) * 100)),
                        "period": f"{d.period_start:%d %b %Y} – {d.period_end:%d %b %Y}" if d.period_start and d.period_end else "not stated"})  # fmt: skip
    return out


__all__ = ["DocumentService", "figures_from_documents"]
