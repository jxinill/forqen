"""Metrics Center: guided business calculators with transparent formulas and saved results.

Inputs are typed in, or filled from imported Finance AI records for a chosen period. Each
input remembers where its value came from, so results are labelled Manual, Imported records
or Imported + manual. Results here are kept separate from the verified Finance overview figures.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html import escape
from typing import Any

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.money import money_view, to_paise
from forqen.modules.finance.metrics.catalog import AD_CHANNELS, METRICS, get_metric, metrics_in
from forqen.modules.finance.metrics.engine import Category, InputKind, InputSpec, Metric, MetricResult, Status
from forqen.modules.finance.metrics.formatting import CURRENCIES, Formatter, Unit
from forqen.modules.finance.metrics.repository import DataSource, SavedCalculationDraft, SavedInput
from forqen.modules.finance.metrics.service import combined_source
from forqen.modules.finance.metrics.sources import ImportedFigures, suggest_ad_categories
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, notice, page_header
from ...design.formatting import md, timestamp
from ...state import flash, show_flash
from .common import can_edit, finance_eyebrow

MANUAL = "Enter values manually"
IMPORTED = "Use my imported records"
SAVED_TAB = "Saved calculations"

_INPUT_LABELS = {i.key: i.label for m in METRICS for i in m.inputs}


@dataclass(frozen=True)
class CalcSettings:
    currency: str
    figures: ImportedFigures | None
    period: tuple[date, date] | None
    signature: str  # changes when the data source changes, which refreshes pre-filled inputs


# ------------------------------------------------------------------ state helpers


def _state() -> dict[str, Any]:
    return st.session_state.setdefault("mc", {"nonce": {}, "loaded": {}, "summary": {}})


def _nonce(metric_key: str) -> int:
    return _state()["nonce"].get(metric_key, 0)


def _bump(metric_key: str) -> None:
    _state()["nonce"][metric_key] = _nonce(metric_key) + 1


def _apply_pending() -> None:
    """Apply widget changes requested on the previous run (before any widget is created)."""
    pending = st.session_state.pop("mc_pending", None)
    if not pending:
        return
    for key, value in pending.items():
        st.session_state[key] = value


# ------------------------------------------------------------------ settings bar


def _clean_multiselect(key: str, options: list[str]) -> None:
    if key in st.session_state:
        st.session_state[key] = [v for v in st.session_state[key] if v in options]


def _settings(services: AppServices, ctx: BusinessContext) -> CalcSettings:
    with st.container(border=True):
        st.markdown("**Calculator settings**")
        left, right = st.columns([1, 2], gap="medium")
        currency = left.selectbox(
            "Currency", list(CURRENCIES), key="mc_currency",
            format_func=lambda c: f"{c} · {CURRENCIES[c].name}",
            help="Used to label money values. Forqen does not convert between currencies.",
        )  # fmt: skip
        bounds, categories = services.finance.filter_options(ctx)
        options = [MANUAL, IMPORTED] if bounds else [MANUAL]
        if st.session_state.get("mc_mode") not in options:
            st.session_state["mc_mode"] = MANUAL
        mode = right.radio(
            "Where should the numbers come from?", options, key="mc_mode", horizontal=True,
            help="Imported records fill in the values they can. You can always change any value.",
        )  # fmt: skip
        if not bounds:
            right.caption("Import transactions in Finance AI to fill calculators from your own records.")

        if mode == IMPORTED and currency != "INR":
            st.warning(
                f"Your imported records are in INR, but the calculator currency is {currency}. Forqen does not "
                "convert currencies, so imported values are not used. Switch to INR to use them.",
                icon=":material/currency_exchange:",
            )
            mode = MANUAL

        if mode == MANUAL:
            period = None
            if st.checkbox("Record a reporting period with saved calculations", key="mc_use_period"):
                today = services.finance.today()
                chosen = st.date_input("Reporting period", value=(today.replace(day=1), today), format="DD/MM/YYYY", key="mc_manual_period")
                if isinstance(chosen, tuple) and len(chosen) == 2:
                    period = (chosen[0], chosen[1])
            return CalcSettings(currency, None, period, "manual")

        low, high = bounds
        c1, c2, c3 = st.columns(3, gap="medium")
        chosen = c1.date_input("Period from your records", value=(low, high), min_value=low, max_value=high,
                               format="DD/MM/YYYY", key=f"mc_period_{low}_{high}")  # fmt: skip
        start, end = (chosen[0], chosen[1]) if isinstance(chosen, tuple) and len(chosen) == 2 else (low, high)
        _clean_multiselect("mc_cogs", categories)
        cogs = c2.multiselect(
            "Which categories are cost of goods sold?", categories, key="mc_cogs", placeholder="Choose categories",
            help="Direct costs of what you sell, e.g. Stock purchases. Needed for gross profit and margins.",
        )  # fmt: skip
        ad_options = [c for c in categories if c not in cogs]
        if "mc_ads" not in st.session_state:
            st.session_state["mc_ads"] = suggest_ad_categories(ad_options)
        _clean_multiselect("mc_ads", ad_options)
        ads = c3.multiselect(
            "Which categories are advertising?", ad_options, key="mc_ads", placeholder="Choose categories",
            help="Used as ad spend in the Advertising & Marketing calculators.",
        )  # fmt: skip
        try:
            figures = services.metrics.imported_figures(ctx, start, end, cogs_categories=cogs, ad_categories=ads, currency=currency)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return CalcSettings(currency, None, None, "manual")
        _review_data(figures)
        signature = json.dumps([str(start), str(end), sorted(cogs), sorted(ads)])
        return CalcSettings(currency, figures, (start, end), signature)


_NOT_MONEY = ("orders", "unique_customers", "days_in_period", "months")


def _review_data(figures: ImportedFigures) -> None:
    fmt = Formatter("INR")
    label = f"Review the data from your records · {figures.period_label} · {figures.transaction_count} transactions"
    with st.expander(label, icon=":material/fact_check:"):
        if "*" in figures.unavailable:
            st.warning(figures.unavailable["*"], icon=":material/info:")
        rows, seen = [], set()
        # One table, one money precision (paise if any amount has paise).
        with money_view(to_paise(item.value) for key, item in figures.values.items() if key not in _NOT_MONEY):
            for key, item in figures.values.items():
                if item.definition in seen and key not in ("orders", "unique_customers"):
                    continue
                seen.add(item.definition)
                shown = fmt.number(item.value, 0) if key in ("orders", "unique_customers", "days_in_period") else (
                    fmt.number(item.value, 2) if key == "months" else fmt.money(item.value))
                rows.append({"Value": _INPUT_LABELS.get(key, key), "Amount": shown, "Where it comes from": item.definition})
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        missing = sorted({reason for key, reason in figures.unavailable.items() if key != "*"})
        for reason in missing:
            st.caption(f"Not available: {reason}")
        st.caption(
            "These values are calculated from your imported transactions. They are not audited accounts, and orders "
            "and customers are approximations. They are labelled “From your records” wherever they are used."
        )


# ------------------------------------------------------------------ one metric


def _widget_value(value: Decimal | None, spec: InputSpec) -> int | float | None:
    if value is None:
        return None
    return int(value) if spec.kind is InputKind.COUNT else float(value)


def _same(widget: Any, value: Decimal) -> bool:
    return widget is not None and Decimal(str(widget)).quantize(Decimal("0.01")) == value.quantize(Decimal("0.01"))


def _input_label(spec: InputSpec, currency: str) -> str:
    unit = f" ({CURRENCIES[currency].symbol.strip()})" if spec.kind is InputKind.MONEY else spec.kind.suffix
    return f"{spec.label}{unit}" + ("" if spec.required else " · optional")


def _result_panel(result: MetricResult, source: DataSource, estimate: bool) -> None:
    badges = [badge(source.label, "neutral" if source is DataSource.MANUAL else "primary")]
    if estimate:
        badges.append(badge("Estimate", "warning"))
    if result.is_available:
        negative = " negative" if result.value is not None and result.value < 0 else ""
        st.html(
            f'<div class="fq-result ok"><div class="label">Result</div>'
            f'<div class="value{negative}">{escape(result.display)}</div>'
            f'<div class="badges">{"".join(badges)}</div></div>'
        )
        st.markdown(f"**What this means:** {result.interpretation}")
    else:
        tone = {Status.MISSING: "", Status.NOT_APPLICABLE: "", Status.INVALID: "bad"}.get(result.status, "warn")
        st.html(
            f'<div class="fq-result {tone}"><div class="label">{escape(result.status.label)}</div>'
            f'<div class="message">{escape(result.message)}</div>'
            f'<div class="badges">{badge("Not available — this is not zero", "neutral")}</div></div>'
        )
    for note in result.notes:
        st.caption(f"ⓘ {note}")


def _save_controls(services: AppServices, ctx: BusinessContext, metric: Metric, settings: CalcSettings,
                   values: dict[str, Any], sources: dict[str, DataSource], confirmations: dict[str, bool],
                   estimate: bool, channel: str) -> None:  # fmt: skip
    today = services.finance.today()
    with st.popover("Save calculation", icon=":material/bookmark_add:"):
        name = st.text_input("Name", value=f"{metric.name} – {today:%d %b %Y}", max_chars=80, key=f"mc_name_{metric.key}")
        if services.metrics.name_taken(ctx, name):
            st.warning("A saved calculation with this name already exists. Saving will not overwrite it; choose another name.")
        period = settings.period
        st.caption(
            f"Saved with: {settings.currency}"
            + (f" · {period[0]:%d %b %Y} – {period[1]:%d %b %Y}" if period else " · no reporting period")
            + (f" · {channel}" if channel else "")
        )
        if st.button("Save", type="primary", key=f"mc_save_{metric.key}"):
            inputs = {
                spec.key: SavedInput(None if values.get(spec.key) is None else str(values[spec.key]),
                                     sources.get(spec.key, DataSource.MANUAL))
                for spec in metric.inputs
            }  # fmt: skip
            draft = SavedCalculationDraft(
                name=name, metric_key=metric.key, inputs=inputs, confirmations=confirmations,
                result_status="", result_value=None, result_display="", result_text="",
                currency=settings.currency, period_start=period[0] if period else None,
                period_end=period[1] if period else None, channel=channel,
                data_source=combined_source(sources.values()), is_estimate=estimate,
            )  # fmt: skip
            try:
                services.metrics.save(ctx, draft)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Saved “{md(name.strip())}”.")
                st.rerun()


def _metric_card(services: AppServices, ctx: BusinessContext, metric: Metric, settings: CalcSettings, channel: str) -> None:
    fmt = Formatter(settings.currency)
    loaded: dict[str, str | None] | None = _state()["loaded"].get(metric.key)
    nonce = _nonce(metric.key)
    figures = settings.figures if not loaded else None

    with st.container(border=True):
        title = f"#### {metric.name}"
        st.markdown(title)
        st.write(metric.explanation)
        st.html(f'<div class="fq-formula"><span class="tag">Formula</span>{escape(metric.formula)}</div>')
        if loaded:
            st.caption("Values loaded from a saved calculation. Reset to start again.")

        values: dict[str, Any] = {}
        sources: dict[str, DataSource] = {}
        grid = st.columns(2, gap="medium")
        for index, spec in enumerate(metric.inputs):
            imported = figures.get(spec.key) if figures else None
            if loaded is not None:
                default = Decimal(loaded[spec.key]) if loaded.get(spec.key) not in (None, "") else None
            else:
                default = imported.value if imported else None
            key = f"mc_in_{metric.key}_{spec.key}_{settings.signature}_{nonce}"
            help_text = spec.help + (f"\n\nFrom your records: {imported.definition}" if imported else "")
            with grid[index % 2]:
                count = spec.kind is InputKind.COUNT
                widget = st.number_input(
                    _input_label(spec, settings.currency),
                    value=_widget_value(default, spec),
                    step=1 if count else (100.0 if spec.kind is InputKind.MONEY else 1.0),
                    format="%d" if count else "%.2f",
                    help=help_text or None,
                    placeholder="Not entered",
                    key=key,
                )
                if imported and _same(widget, imported.value):
                    st.caption("From your records")
                elif imported and widget is not None:
                    st.caption(f"Changed by you (records: {fmt.money(imported.value) if spec.kind is InputKind.MONEY else fmt.number(imported.value)})")
                elif figures and spec.key in figures.unavailable and widget is None:
                    st.caption(f"Not in your records: {figures.unavailable[spec.key]}")
                elif loaded is not None and widget is not None:
                    st.caption("From saved calculation")
            values[spec.key] = widget
            if widget is not None:
                from_records = imported is not None and _same(widget, imported.value)
                loaded_value = loaded.get(spec.key) if loaded is not None else None
                was_imported = (
                    loaded_value not in (None, "")
                    and _same(widget, Decimal(loaded_value))
                    and _state().get("loaded_sources", {}).get(metric.key, {}).get(spec.key) == "imported"
                )
                sources[spec.key] = DataSource.IMPORTED if (from_records or was_imported) else DataSource.MANUAL

        confirmations = {
            c.key: st.checkbox(c.label, key=f"mc_conf_{metric.key}_{c.key}_{nonce}") for c in metric.confirmations
        }
        estimate = metric.always_estimate or st.checkbox(
            "Some of these values are estimates", key=f"mc_est_{metric.key}_{nonce}",
            help="Results built from estimates are labelled “Estimate”.",
        )  # fmt: skip

        result = services.metrics.calculate(metric.key, values, currency=settings.currency, confirmations=confirmations)
        source = combined_source(sources.values())
        if settings.figures and source is DataSource.MIXED:
            st.warning(
                f"Some values were typed in and some come from your records ({settings.figures.period_label}). "
                "Make sure the typed values cover the same period and definitions.",
                icon=":material/merge_type:",
            )
        _result_panel(result, source, estimate)
        if metric.caveats:
            with st.expander("Things to keep in mind", icon=":material/lightbulb:"):
                for caveat in metric.caveats:
                    st.markdown(f"- {caveat}")

        actions = st.columns([1, 1, 3])
        if actions[0].button("Reset", key=f"mc_reset_{metric.key}", icon=":material/restart_alt:", help="Clear this calculator"):
            _state()["loaded"].pop(metric.key, None)
            _state()["summary"].pop(metric.key, None)
            _bump(metric.key)
            st.rerun()
        if result.is_available and can_edit(ctx):
            with actions[1]:
                _save_controls(services, ctx, metric, settings, values, sources, confirmations, estimate, channel)

    summary = _state()["summary"]
    if result.is_available:
        summary[metric.key] = {
            "Metric": metric.name,
            "Category": metric.category.label,
            "Result": result.display,
            "_value": str(result.value) if result.value is not None else "",
            "_unit": metric.unit.value,
            "Source": source.label,
            "Estimate": "Yes" if estimate else "No",
            "Currency": settings.currency,
            "Period": f"{settings.period[0]:%d %b %Y} – {settings.period[1]:%d %b %Y}" if settings.period else "",
            "Channel": channel,
            "Formula": metric.formula,
            "Inputs": "; ".join(f"{s.label} = {values[s.key]}" for s in metric.inputs if values.get(s.key) is not None),
        }
    else:
        summary.pop(metric.key, None)


# ------------------------------------------------------------------ category tabs


def _receivables_and_payables(settings: CalcSettings) -> None:
    figures = settings.figures
    with st.container(border=True):
        st.markdown("**Accounts receivable and payable summary**")
        if figures is None:
            st.caption("Choose “Use my imported records” above to see receivables from your invoices and unpaid expenses from your records.")
            return
        fmt = Formatter("INR")
        aging = figures.receivables
        if aging and aging.open_invoices:
            # The caption and the aging table are one view: the buckets add up to the outstanding total as displayed.
            with money_view(to_paise(v) for v in (aging.outstanding, aging.overdue, *(b.amount for b in aging.buckets))):
                caption = (f"Receivables from your invoices, as of today: {fmt.money(aging.outstanding)} outstanding on "
                           f"{aging.open_invoices} invoice(s), {fmt.money(aging.overdue)} overdue.")  # fmt: skip
                rows = [{"Age": b.label, "Amount": fmt.money(b.amount), "Invoices": b.count} for b in aging.buckets]
            st.caption(caption)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption("No unpaid invoices. Add invoices in Invoices & payments to see receivables here.")
        payables = figures.payables
        if payables:
            st.caption(
                f"Payables: {fmt.money(payables.pending_expenses)} across {payables.pending_count} expense(s) marked "
                f"Pending in {figures.period_label}. Forqen does not track supplier bills yet, so this only covers "
                "expenses you imported as Pending."
            )


def _category_tab(services: AppServices, ctx: BusinessContext, category: Category, settings: CalcSettings) -> None:
    st.caption(category.description)
    metrics = metrics_in(category)
    keys = [m.key for m in metrics]
    pick_key = f"mc_pick_{category.value}"
    if st.session_state.get(pick_key) not in keys:
        st.session_state[pick_key] = keys[0]
    left, right = st.columns([2, 1], gap="medium")
    chosen = left.selectbox("Choose a metric", keys, key=pick_key, format_func=lambda k: get_metric(k).name)
    channel = ""
    if category is Category.MARKETING:
        channel = right.selectbox("Advertising channel", AD_CHANNELS, key="mc_channel",
                                  help="Saved with the calculation, so results from different channels are not mixed up.")  # fmt: skip
    if category is Category.CASH:
        _receivables_and_payables(settings)
    if category is Category.INVENTORY:
        st.caption(
            "These calculators use figures you enter. Automatic stock-out and slow-moving alerts need item-level "
            "stock records, which will come from the planned Inventory AI module."
        )
    _metric_card(services, ctx, get_metric(chosen), settings, channel)


# ------------------------------------------------------------------ saved calculations


def _saved_tab(services: AppServices, ctx: BusinessContext) -> None:
    saved = services.metrics.saved(ctx)
    if not saved:
        empty_state("No saved calculations yet", "Calculate a metric and use “Save calculation” to keep it here.", glyph="☆")
        return
    rows = [
        {
            "Name": s.name,
            "Metric": get_metric(s.metric_key).name,
            "Category": get_metric(s.metric_key).category.label,
            "Result": s.result_display,
            "Source": s.data_source.label,
            "Estimate": "Yes" if s.is_estimate else "No",
            "Currency": s.currency,
            "Period": f"{s.period_start:%d %b %Y} – {s.period_end:%d %b %Y}" if s.period_start and s.period_end else "",
            "Channel": s.channel,
            "Saved": timestamp(s.created_at),
            "Saved by": s.created_by or "",
        }
        for s in saved
    ]
    frame = pd.DataFrame(rows)
    st.dataframe(frame, hide_index=True, width="stretch")
    st.download_button("Download saved calculations (CSV)", frame.to_csv(index=False), file_name="forqen_saved_metrics.csv",
                       mime="text/csv", icon=":material/download:")  # fmt: skip

    pick = st.selectbox("Open a saved calculation", saved, format_func=lambda s: f"{s.name} · {s.result_display}", key="mc_saved_pick")
    metric = get_metric(pick.metric_key)
    with st.container(border=True):
        st.markdown(f"**{md(pick.name)}** · {metric.name} = **{md(pick.result_display)}**")
        st.caption(md(pick.result_text))
        st.html(f'<div class="fq-formula"><span class="tag">Formula</span>{escape(metric.formula)}</div>')
        st.dataframe(
            pd.DataFrame([{"Input": spec.label, "Value": pick.inputs[spec.key].value if spec.key in pick.inputs else None,
                           "Source": pick.inputs[spec.key].source.label if spec.key in pick.inputs else ""}
                          for spec in metric.inputs]),
            hide_index=True, width="stretch",
        )  # fmt: skip
        c1, c2 = st.columns([1, 1])
        if c1.button("Recalculate with different inputs", icon=":material/edit_note:", key=f"mc_open_{pick.id}"):
            state = _state()
            _bump(metric.key)
            state["loaded"][metric.key] = {k: v.value for k, v in pick.inputs.items()}
            state.setdefault("loaded_sources", {})[metric.key] = {k: v.source.value for k, v in pick.inputs.items()}
            pending = {"mc_currency": pick.currency, "mc_mode": MANUAL, f"mc_pick_{metric.category.value}": metric.key}
            for key, value in pick.confirmations.items():
                pending[f"mc_conf_{metric.key}_{key}_{_nonce(metric.key)}"] = value
            st.session_state["mc_pending"] = pending
            flash(f"Loaded “{md(pick.name)}” into the {metric.category.label} tab. Change any value to recalculate.")
            st.rerun()
        if can_edit(ctx):
            with c2.popover("Delete", icon=":material/delete:"):
                st.write(f"Delete “{md(pick.name)}”? This cannot be undone.")
                if st.button("Yes, delete", type="primary", key=f"mc_delete_{pick.id}"):
                    services.metrics.delete_saved(ctx, pick.id)
                    flash(f"Deleted “{md(pick.name)}”.")
                    st.rerun()


# ------------------------------------------------------------------ page


def _summary_section() -> None:
    summary = _state()["summary"]
    st.markdown("#### Results summary")
    if not summary:
        st.caption("Results you calculate in this session appear here, ready to download.")
        return
    entries = [dict(e) for e in summary.values()]
    money_rows = [e for e in entries if e.get("_unit") == Unit.MONEY.value and e.get("_value")]
    with money_view(to_paise(Decimal(e["_value"])) for e in money_rows):  # one table, one money precision
        for e in money_rows:
            e["Result"] = Formatter(e["Currency"]).money(Decimal(e["_value"]))
    frame = pd.DataFrame([{k: v for k, v in e.items() if not k.startswith("_")} for e in entries])
    st.dataframe(frame[["Metric", "Result", "Source", "Estimate", "Currency", "Period", "Channel"]], hide_index=True, width="stretch")
    c1, c2 = st.columns([1, 3])
    c1.download_button("Download results (CSV)", frame.to_csv(index=False), file_name="forqen_metrics_results.csv",
                       mime="text/csv", icon=":material/download:")  # fmt: skip
    if c2.button("Clear summary", icon=":material/clear_all:"):
        summary.clear()
        st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    _apply_pending()
    page_header(
        "Metrics Center",
        "Work out the numbers that matter: ad returns, margins, growth, customer value, cash and stock. "
        "Every result shows its formula and what it means.",
        eyebrow=finance_eyebrow(ctx),
    )
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    notice(
        "Calculator results depend on the values used. Values you type are labelled Manual input; values taken "
        "from your imported records show their period. These results are kept separate from the verified figures "
        "on the Finance overview, and they are not formal accounts or tax advice.",
        title="How this works",
        tone="info",
    )
    settings = _settings(services, ctx)
    tabs = st.tabs([c.label for c in Category] + [SAVED_TAB])
    for tab, category in zip(tabs, Category, strict=False):
        with tab:
            _category_tab(services, ctx, category, settings)
    with tabs[-1]:
        _saved_tab(services, ctx)
    _summary_section()
