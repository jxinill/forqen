"""Business profile use cases."""

from __future__ import annotations

from forqen.errors import ValidationError
from forqen.i18n import LANGUAGES, tr

from collections.abc import Iterable
from dataclasses import fields

from forqen.data.database import Database
from forqen.data.repositories import BusinessRepository
from forqen.models.audit import AuditEntry
from forqen.models.business import MONTH_NAMES, BusinessProfile, BusinessProfileInput, InvoiceProfile
from forqen.models.identity import Permission
from forqen.models.payments import clean_payee, normalise_upi
from forqen.services.auth import BusinessContext

_FIELD_LABELS = {
    "name": "name",
    "country_code": "country",
    "currency_code": "currency",
    "business_type": "business type",
    "state": "state",
    "city": "city",
}


def _sentence(text: str) -> str:
    """Capital first letter and a full stop, leaving the rest alone ("AI" stays "AI", unlike str.capitalize)."""
    return text[:1].upper() + text[1:] + "."


class BusinessService:
    def __init__(self, db: Database) -> None:
        self._businesses = BusinessRepository(db)

    def get_profile(self, ctx: BusinessContext) -> BusinessProfile:
        ctx.require(Permission.BUSINESS_VIEW)
        return self._businesses.get(ctx.business.id)

    def update_profile(self, ctx: BusinessContext, data: BusinessProfileInput) -> BusinessProfile:
        ctx.require(Permission.BUSINESS_EDIT)
        clean = data.validated()
        before = self._businesses.get(ctx.business.id)
        after = self._businesses.update(ctx.business.id, clean)

        changed = [
            _FIELD_LABELS[f.name]
            for f in fields(BusinessProfileInput)
            if getattr(before, f.name) != getattr(after, f.name)
        ]
        if changed:
            ctx.audit_log().record(
                "business.profile_updated",
                user_id=ctx.principal.user.id,
                details="Changed " + ", ".join(changed) + ".",
            )
        return after

    def complete_setup(self, ctx: BusinessContext, data: BusinessProfileInput, *, ai_enabled: bool, fy_start_month: int) -> None:
        """The first-run "Set up your business" step: profile, financial year start and the AI choice. Owner only."""
        ctx.require(Permission.DATA_CONTROL)
        self._businesses.update(ctx.business.id, data.validated())
        self._businesses.set_choices(ctx.business.id, ai_enabled=ai_enabled, share_names=False, fy_start_month=fy_start_month)
        self._businesses.mark_setup_done(ctx.business.id)
        ctx.audit_log().record("business.setup", user_id=ctx.principal.user.id,
                               details=f"Set up the business; AI explanations {'on' if ai_enabled else 'off'}, financial year "
                                       f"starting in {MONTH_NAMES[fy_start_month - 1]}.")  # fmt: skip

    def set_invoice_profile(self, ctx: BusinessContext, profile: InvoiceProfile) -> None:
        """Legal name, address, state, GSTIN, bank details, payment terms, notes and number prefixes. Owner only."""
        ctx.require(Permission.DATA_CONTROL)
        clean = profile.validated()
        self._businesses.set_invoice_profile(ctx.business.id, clean)
        ctx.audit_log().record("business.invoice_details", user_id=ctx.principal.user.id,
                               details="Invoice details saved" + ("; GSTIN set" if clean.gstin else "; no GSTIN") + ".")  # fmt: skip

    def logo(self, ctx: BusinessContext) -> bytes | None:
        return self._businesses.logo(ctx.business.id)

    def set_logo(self, ctx: BusinessContext, data: bytes | None) -> None:
        """A PNG or JPEG logo (up to 2 MB), checked and re-saved as a small PNG; None removes it. Owner only."""
        ctx.require(Permission.DATA_CONTROL)
        image = None if data is None else clean_logo(data)
        self._businesses.set_logo(ctx.business.id, image)
        ctx.audit_log().record("business.logo", user_id=ctx.principal.user.id, details="Logo " + ("updated." if image else "removed."))

    def set_payment_details(self, ctx: BusinessContext, *, upi_id: str, payee_name: str) -> None:
        """The UPI ID and payment display name used in payment reminders. Owner only."""
        ctx.require(Permission.DATA_CONTROL)
        upi, payee = normalise_upi(upi_id), clean_payee(payee_name)
        self._businesses.set_payment_details(ctx.business.id, upi_id=upi, payee_name=payee)
        ctx.audit_log().record("business.payment_details", user_id=ctx.principal.user.id,
                               details="UPI ID " + ("set" if upi else "removed") + "; payment name " + (f"set to {payee}" if payee else "cleared") + ".")  # fmt: skip

    def set_default_language(self, ctx: BusinessContext, language: str) -> None:
        """For members who have not chosen a language. Owner only."""
        ctx.require(Permission.DATA_CONTROL)
        if language not in LANGUAGES:
            raise ValidationError(tr("services.accounts.choose_a_language"))
        self._businesses.set_default_language(ctx.business.id, language)
        ctx.audit_log().record("business.default_language", user_id=ctx.principal.user.id, details=f"Default language set to {language}.")

    def set_choices(self, ctx: BusinessContext, *, ai_enabled: bool, share_names: bool, fy_start_month: int) -> None:
        """AI explanations on or off, names shared with the AI or not, and the financial year start. Owner only."""
        ctx.require(Permission.DATA_CONTROL)
        before = self._businesses.get(ctx.business.id)
        self._businesses.set_choices(ctx.business.id, ai_enabled=ai_enabled, share_names=share_names, fy_start_month=fy_start_month)
        changes = []
        if before.ai_enabled != ai_enabled:
            changes.append(tr("services.business_service.ai_explanations", value=tr("services.business_service.on") if ai_enabled else tr("services.business_service.off")))
        if before.share_names != share_names:
            changes.append(tr("services.business_service.customer_supplier_and_staff_names") + (tr("services.business_service.shared_with_the_ai") if share_names else tr("services.business_service.hidden_from_the_ai")))
        if before.fy_start_month != fy_start_month:
            changes.append(tr("services.business_service.financial_year_starts_in", MONTH_NAMES=MONTH_NAMES[fy_start_month - 1]))
        if changes:
            ctx.audit_log().record("business.choices_changed", user_id=ctx.principal.user.id, details=_sentence("; ".join(changes)))

    def dismiss_checklist(self, ctx: BusinessContext) -> None:
        ctx.require(Permission.DATA_CONTROL)
        self._businesses.dismiss_checklist(ctx.business.id)

    def recent_activity(self, ctx: BusinessContext, limit: int = 8) -> list[AuditEntry]:
        ctx.require(Permission.AUDIT_VIEW)
        return ctx.audit_log().recent(limit)

    def activity(self, ctx: BusinessContext, modules: Iterable[str], limit: int = 6) -> list[AuditEntry]:
        """Recent activity of some modules (e.g. "finance") for a section's feed: only for people who may see the activity
        log, and only events of modules they may see. Nothing for anyone else."""
        if not ctx.can(Permission.AUDIT_VIEW):
            return []
        allowed = {m for m in modules if (need := ACTIVITY_PERMISSIONS.get(m)) is not None and ctx.can(need)}
        found = [e for e in ctx.audit_log().recent(100) if e.action.split(".", 1)[0] in allowed]
        return found[:limit]


# The activity log's events by module, and what a person needs to see each module's events in a section's feed.
ACTIVITY_PERMISSIONS = {"finance": Permission.FINANCE_VIEW, "sales": Permission.SALES_VIEW, "inventory": Permission.INVENTORY_VIEW,
                        "product": Permission.INVENTORY_VIEW, "admin": Permission.ADMIN_VIEW, "payroll": Permission.PAYROLL_VIEW}  # fmt: skip

LOGO_MAX_BYTES = 2 * 1024 * 1024


def clean_logo(data: bytes) -> bytes:
    """The uploaded logo, opened and re-saved as a PNG of at most 600 x 300 pixels (nothing else in the file survives)."""
    import io

    from PIL import Image, UnidentifiedImageError

    from forqen.errors import ValidationError

    if not data or len(data) > LOGO_MAX_BYTES:
        raise ValidationError(tr("services.business_service.upload_a_png_or_jpeg_logo"))
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ("PNG", "JPEG"):
                raise ValidationError(tr("services.business_service.upload_a_png_or_jpeg_logo_2"))
            if img.width * img.height > 25_000_000:
                raise ValidationError(tr("services.business_service.that_image_is_too_large"))
            img = img.convert("RGBA")
            img.thumbnail((600, 300))
            out = io.BytesIO()
            img.save(out, format="PNG")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValidationError(tr("services.business_service.that_file_is_not_a_png")) from exc
    return out.getvalue()

