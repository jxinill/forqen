"""Metrics Center: guided business calculators with transparent formulas and saved results.

Inputs are typed in, or filled from imported Finance AI records for a chosen period. Each
input remembers where its value came from, so results are labelled Manual, Imported records
or Imported + manual. Results here are kept separate from the verified Finance overview figures.
"""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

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
from ...state import flash, scoped_key, show_flash
from .common import can_edit, finance_eyebrow

MANUAL = lt("finance.metrics_center.enter_values_manually")
IMPORTED = lt("finance.metrics_center.use_my_imported_records")
SAVED_TAB = lt("finance.metrics_center.saved_calculations")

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
        st.markdown(tr("finance.metrics_center.calculator_settings"))
        left, right = st.columns([1, 2], gap="medium")
        currency = left.selectbox(
            tr("finance.metrics_center.currency"), list(CURRENCIES), key="mc_currency",
            format_func=lambda c: str(f"{c} · {CURRENCIES[c].name}"),
            help=tr("finance.metrics_center.used_to_label_money_values_forqen"),
        )  # fmt: skip
        bounds, categories = services.finance.filter_options(ctx)
        options = [str(MANUAL), str(IMPORTED)] if bounds else [str(MANUAL)]
        if st.session_state.get("mc_mode") not in options:
            st.session_state["mc_mode"] = str(MANUAL)
        mode = right.radio(
            tr("finance.metrics_center.where_should_the_numbers_come_from"), options, key="mc_mode", horizontal=True,
            help=tr("finance.metrics_center.imported_records_fill_in_the_values"),
        )  # fmt: skip
        if not bounds:
            right.caption(tr("finance.metrics_center.import_transactions_in_finance_ai_to"))

        if mode == str(IMPORTED) and currency != "INR":
            st.warning(
                tr("finance.metrics_center.your_imported_records_are_in_inr", currency=currency),
                icon=":material/currency_exchange:",
            )
            mode = str(MANUAL)

        if mode == str(MANUAL):
            period = None
            if st.checkbox(tr("finance.metrics_center.record_a_reporting_period_with_saved"), key="mc_use_period"):
                today = services.finance.today()
                chosen = st.date_input(tr("finance.metrics_center.reporting_period"), value=(today.replace(day=1), today), format="DD/MM/YYYY", key="mc_manual_period")
                if isinstance(chosen, tuple) and len(chosen) == 2:
                    period = (chosen[0], chosen[1])
            return CalcSettings(currency, None, period, "manual")

        low, high = bounds
        c1, c2, c3 = st.columns(3, gap="medium")
        chosen = c1.date_input(tr("finance.metrics_center.period_from_your_records"), value=(low, high), min_value=low, max_value=high,
                               format="DD/MM/YYYY", key=f"mc_period_{low}_{high}")  # fmt: skip
        start, end = (chosen[0], chosen[1]) if isinstance(chosen, tuple) and len(chosen) == 2 else (low, high)
        _clean_multiselect("mc_cogs", categories)
        cogs = c2.multiselect(
            tr("finance.metrics_center.which_categories_are_cost_of_goods"), categories, key="mc_cogs", placeholder=tr("finance.metrics_center.choose_categories"),
            help=tr("finance.metrics_center.direct_costs_of_what_you_sell"),
        )  # fmt: skip
        ad_options = [c for c in categories if c not in cogs]
        if "mc_ads" not in st.session_state:
            st.session_state["mc_ads"] = suggest_ad_categories(ad_options)
        _clean_multiselect("mc_ads", ad_options)
        ads = c3.multiselect(
            tr("finance.metrics_center.which_categories_are_advertising"), ad_options, key="mc_ads", placeholder=tr("finance.metrics_center.choose_categories"),
            help=tr("finance.metrics_center.used_as_ad_spend_in_the"),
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
    label = tr("finance.metrics_center.review_the_data_from_your_records", period_label=figures.period_label, transaction_count=figures.transaction_count)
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
                rows.append({tr("finance.metrics_center.value"): _INPUT_LABELS.get(key, key), tr("finance.metrics_center.amount"): shown, tr("finance.metrics_center.where_it_comes_from"): item.definition})
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        missing = sorted({reason for key, reason in figures.unavailable.items() if key != "*"})
        for reason in missing:
            st.caption(tr("finance.metrics_center.not_available", reason=reason))
        st.caption(
            tr("finance.metrics_center.these_values_are_calculated_from_your")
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
    return f"{spec.label}{unit}" + ("" if spec.required else tr("finance.metrics_center.optional"))


def _result_panel(result: MetricResult, source: DataSource, estimate: bool) -> None:
    badges = [badge(source.label, "neutral" if source is DataSource.MANUAL else "primary")]
    if estimate:
        badges.append(badge(tr("finance.metrics_center.estimate"), "warning"))
    if result.is_available:
        negative = " negative" if result.value is not None and result.value < 0 else ""
        st.html(
            f'<div class="fq-result ok"><div class="label">{escape(tr("finance.metrics_center.result"))}</div>'
            f'<div class="value{negative}">{escape(result.display)}</div>'
            f'<div class="badges">{"".join(badges)}</div></div>'
        )
        st.markdown(tr("finance.metrics_center.what_this_means", interpretation=result.interpretation))
    else:
        tone = {Status.MISSING: "", Status.NOT_APPLICABLE: "", Status.INVALID: "bad"}.get(result.status, "warn")
        st.html(
            f'<div class="fq-result {tone}"><div class="label">{escape(result.status.label)}</div>'
            f'<div class="message">{escape(result.message)}</div>'
            f'<div class="badges">{badge(tr("finance.metrics_center.not_available_not_zero"), "neutral")}</div></div>'
        )
    for note in result.notes:
        st.caption(f"ⓘ {note}")


def _save_controls(services: AppServices, ctx: BusinessContext, metric: Metric, settings: CalcSettings,
                   values: dict[str, Any], sources: dict[str, DataSource], confirmations: dict[str, bool],
                   estimate: bool, channel: str) -> None:  # fmt: skip
    today = services.finance.today()
    with st.popover(tr("finance.metrics_center.save_calculation"), icon=":material/bookmark_add:"):
        name = st.text_input(tr("finance.metrics_center.name"), value=f"{metric.name} – {today:%d %b %Y}", max_chars=80, key=f"mc_name_{metric.key}")
        if services.metrics.name_taken(ctx, name):
            st.warning(tr("finance.metrics_center.a_saved_calculation_with_this_name"))
        period = settings.period
        st.caption(
            tr("finance.metrics_center.saved_with", currency=settings.currency)
            + (f" · {period[0]:%d %b %Y} – {period[1]:%d %b %Y}" if period else tr("finance.metrics_center.no_reporting_period"))
            + (f" · {channel}" if channel else "")
        )
        if st.button(tr("finance.metrics_center.save"), type="primary", key=f"mc_save_{metric.key}"):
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
                flash(tr("finance.metrics_center.saved", strip=md(name.strip())))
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
        st.html(f'<div class="fq-formula"><span class="tag">{escape(tr("finance.metrics_center.formula"))}</span>{escape(metric.formula)}</div>')
        if loaded:
            st.caption(tr("finance.metrics_center.values_loaded_from_a_saved_calculation"))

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
            help_text = spec.help + (tr("finance.metrics_center.from_your_records", definition=imported.definition) if imported else "")
            with grid[index % 2]:
                count = spec.kind is InputKind.COUNT
                widget = st.number_input(
                    _input_label(spec, settings.currency),
                    value=_widget_value(default, spec),
                    step=1 if count else (100.0 if spec.kind is InputKind.MONEY else 1.0),
                    format="%d" if count else "%.2f",
                    help=help_text or None,
                    placeholder=tr("finance.metrics_center.not_entered"),
                    key=key,
                )
                if imported and _same(widget, imported.value):
                    st.caption(tr("finance.metrics_center.from_your_records_2"))
                elif imported and widget is not None:
                    st.caption(tr("finance.metrics_center.changed_by_you_records", value=fmt.money(imported.value) if spec.kind is InputKind.MONEY else fmt.number(imported.value)))
                elif figures and spec.key in figures.unavailable and widget is None:
                    st.caption(tr("finance.metrics_center.not_in_your_records", unavailable=figures.unavailable[spec.key]))
                elif loaded is not None and widget is not None:
                    st.caption(tr("finance.metrics_center.from_saved_calculation"))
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
            tr("finance.metrics_center.some_of_these_values_are_estimates"), key=f"mc_est_{metric.key}_{nonce}",
            help=tr("finance.metrics_center.results_built_from_estimates_are_labelled"),
        )  # fmt: skip

        result = services.metrics.calculate(metric.key, values, currency=settings.currency, confirmations=confirmations)
        source = combined_source(sources.values())
        if settings.figures and source is DataSource.MIXED:
            st.warning(
                tr("finance.metrics_center.some_values_were_typed_in_and", period_label=settings.figures.period_label),
                icon=":material/merge_type:",
            )
        _result_panel(result, source, estimate)
        if metric.caveats:
            with st.expander(tr("finance.metrics_center.things_to_keep_in_mind"), icon=":material/lightbulb:"):
                for caveat in metric.caveats:
                    st.markdown(f"- {caveat}")

        actions = st.columns([1, 1, 3])
        if actions[0].button(tr("finance.metrics_center.reset"), key=f"mc_reset_{metric.key}", icon=":material/restart_alt:", help=tr("finance.metrics_center.clear_this_calculator")):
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
            tr("finance.metrics_center.metric"): metric.name,
            tr("finance.metrics_center.category"): metric.category.label,
            tr("finance.metrics_center.result"): result.display,
            "_value": str(result.value) if result.value is not None else "",
            "_unit": metric.unit.value,
            tr("finance.metrics_center.source"): source.label,
            tr("finance.metrics_center.estimate"): tr("finance.metrics_center.yes") if estimate else tr("finance.metrics_center.no"),
            tr("finance.metrics_center.currency"): settings.currency,
            tr("finance.metrics_center.period"): f"{settings.period[0]:%d %b %Y} – {settings.period[1]:%d %b %Y}" if settings.period else "",
            tr("finance.metrics_center.channel"): channel,
            tr("finance.metrics_center.formula"): metric.formula,
            tr("finance.metrics_center.inputs"): "; ".join(f"{s.label} = {values[s.key]}" for s in metric.inputs if values.get(s.key) is not None),
        }
    else:
        summary.pop(metric.key, None)


# ------------------------------------------------------------------ category tabs


def _receivables_and_payables(settings: CalcSettings) -> None:
    figures = settings.figures
    with st.container(border=True):
        st.markdown(tr("finance.metrics_center.accounts_receivable_and_payable_summary"))
        if figures is None:
            st.caption(tr("finance.metrics_center.choose_use_my_imported_records_above"))
            return
        fmt = Formatter("INR")
        aging = figures.receivables
        if aging and aging.open_invoices:
            # The caption and the aging table are one view: the buckets add up to the outstanding total as displayed.
            with money_view(to_paise(v) for v in (aging.outstanding, aging.overdue, *(b.amount for b in aging.buckets))):
                caption = (tr("finance.metrics_center.receivables_from_your_invoices_as_of", outstanding=fmt.money(aging.outstanding), open_invoices=aging.open_invoices, overdue=fmt.money(aging.overdue)))  # fmt: skip
                rows = [{tr("finance.metrics_center.age"): b.label, tr("finance.metrics_center.amount"): fmt.money(b.amount), tr("finance.metrics_center.invoices"): b.count} for b in aging.buckets]
            st.caption(caption)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption(tr("finance.metrics_center.no_unpaid_invoices_add_invoices_in"))
        payables = figures.payables
        if payables:
            st.caption(
                tr("finance.metrics_center.payables_across_expense_s_marked_pending", pending_expenses=fmt.money(payables.pending_expenses), pending_count=payables.pending_count, period_label=figures.period_label)
            )


def _category_tab(services: AppServices, ctx: BusinessContext, category: Category, settings: CalcSettings) -> None:
    st.caption(category.description)
    metrics = metrics_in(category)
    keys = [m.key for m in metrics]
    pick_key = f"mc_pick_{category.value}"
    if st.session_state.get(pick_key) not in keys:
        st.session_state[pick_key] = keys[0]
    left, right = st.columns([2, 1], gap="medium")
    chosen = left.selectbox(tr("finance.metrics_center.choose_a_metric"), keys, key=pick_key, format_func=lambda k: str(get_metric(k).name))
    channel = ""
    if category is Category.MARKETING:
        channel = right.selectbox(tr("finance.metrics_center.advertising_channel"), AD_CHANNELS, key="mc_channel",
                                  help=tr("finance.metrics_center.saved_with_the_calculation_so_results"))  # fmt: skip
    if category is Category.CASH:
        _receivables_and_payables(settings)
    if category is Category.INVENTORY:
        st.caption(
            tr("finance.metrics_center.these_calculators_use_figures_you_enter")
        )
    _metric_card(services, ctx, get_metric(chosen), settings, channel)


# ------------------------------------------------------------------ saved calculations


def _saved_tab(services: AppServices, ctx: BusinessContext) -> None:
    saved = services.metrics.saved(ctx)
    if not saved:
        empty_state(tr("finance.metrics_center.no_saved_calculations_yet"), tr("finance.metrics_center.calculate_a_metric_and_use_save"), glyph="☆")
        return
    rows = [
        {
            tr("finance.metrics_center.name"): s.name,
            tr("finance.metrics_center.metric"): get_metric(s.metric_key).name,
            tr("finance.metrics_center.category"): get_metric(s.metric_key).category.label,
            tr("finance.metrics_center.result"): s.result_display,
            tr("finance.metrics_center.source"): s.data_source.label,
            tr("finance.metrics_center.estimate"): tr("finance.metrics_center.yes") if s.is_estimate else tr("finance.metrics_center.no"),
            tr("finance.metrics_center.currency"): s.currency,
            tr("finance.metrics_center.period"): f"{s.period_start:%d %b %Y} – {s.period_end:%d %b %Y}" if s.period_start and s.period_end else "",
            tr("finance.metrics_center.channel"): s.channel,
            tr("finance.metrics_center.saved_2"): timestamp(s.created_at),
            tr("finance.metrics_center.saved_by"): s.created_by or "",
        }
        for s in saved
    ]
    frame = pd.DataFrame(rows)
    st.dataframe(frame, hide_index=True, width="stretch")
    st.download_button(tr("finance.metrics_center.download_saved_calculations_csv"), frame.to_csv(index=False), file_name="forqen_saved_metrics.csv",
                       mime="text/csv", icon=":material/download:")  # fmt: skip

    pick = st.selectbox(tr("finance.metrics_center.open_a_saved_calculation"), saved, format_func=lambda s: str(f"{s.name} · {s.result_display}"), key="mc_saved_pick")
    metric = get_metric(pick.metric_key)
    with st.container(border=True):
        st.markdown(f"**{md(pick.name)}** · {metric.name} = **{md(pick.result_display)}**")
        st.caption(md(pick.result_text))
        st.html(f'<div class="fq-formula"><span class="tag">{escape(tr("finance.metrics_center.formula"))}</span>{escape(metric.formula)}</div>')
        st.dataframe(
            pd.DataFrame([{tr("finance.metrics_center.input"): spec.label, tr("finance.metrics_center.value"): pick.inputs[spec.key].value if spec.key in pick.inputs else None,
                           tr("finance.metrics_center.source"): pick.inputs[spec.key].source.label if spec.key in pick.inputs else ""}
                          for spec in metric.inputs]),
            hide_index=True, width="stretch",
        )  # fmt: skip
        c1, c2 = st.columns([1, 1])
        if c1.button(tr("finance.metrics_center.recalculate_with_different_inputs"), icon=":material/edit_note:", key=f"mc_open_{pick.id}"):
            state = _state()
            _bump(metric.key)
            state["loaded"][metric.key] = {k: v.value for k, v in pick.inputs.items()}
            state.setdefault("loaded_sources", {})[metric.key] = {k: v.source.value for k, v in pick.inputs.items()}
            pending = {"mc_currency": pick.currency, "mc_mode": str(MANUAL), f"mc_pick_{metric.category.value}": metric.key}
            for key, value in pick.confirmations.items():
                pending[f"mc_conf_{metric.key}_{key}_{_nonce(metric.key)}"] = value
            st.session_state["mc_pending"] = pending
            flash(tr("finance.metrics_center.loaded_into_the_tab_change_any", name=md(pick.name), label=metric.category.label))
            st.rerun()
        if can_edit(ctx):
            with c2.popover(tr("finance.metrics_center.delete"), icon=":material/delete:"):
                st.write(tr("finance.metrics_center.delete_this_cannot_be_undone", name=md(pick.name)))
                if st.button(tr("finance.metrics_center.yes_delete"), type="primary", key=f"mc_delete_{pick.id}"):
                    services.metrics.delete_saved(ctx, pick.id)
                    flash(tr("finance.metrics_center.deleted", name=md(pick.name)))
                    st.rerun()


# ------------------------------------------------------------------ page


def _summary_section() -> None:
    summary = _state()["summary"]
    st.markdown(tr("finance.metrics_center.results_summary"))
    if not summary:
        st.caption(tr("finance.metrics_center.results_you_calculate_in_this_session"))
        return
    entries = [dict(e) for e in summary.values()]
    money_rows = [e for e in entries if e.get("_unit") == Unit.MONEY.value and e.get("_value")]
    with money_view(to_paise(Decimal(e["_value"])) for e in money_rows):  # one table, one money precision
        for e in money_rows:
            e[tr("finance.metrics_center.result")] = Formatter(e[tr("finance.metrics_center.currency")]).money(Decimal(e["_value"]))
    frame = pd.DataFrame([{k: v for k, v in e.items() if not k.startswith("_")} for e in entries])
    st.dataframe(frame[[tr("finance.metrics_center.metric"), tr("finance.metrics_center.result"), tr("finance.metrics_center.source"), tr("finance.metrics_center.estimate"), tr("finance.metrics_center.currency"), tr("finance.metrics_center.period"), tr("finance.metrics_center.channel")]], hide_index=True, width="stretch")
    c1, c2 = st.columns([1, 3])
    c1.download_button(tr("finance.metrics_center.download_results_csv"), frame.to_csv(index=False), file_name="forqen_metrics_results.csv",
                       mime="text/csv", icon=":material/download:")  # fmt: skip
    if c2.button(tr("finance.metrics_center.clear_summary"), icon=":material/clear_all:"):
        summary.clear()
        st.rerun()


def keep_to(ctx: BusinessContext | None) -> None:
    """The calculator's values and loaded calculations belong to one business, person and role: after a switch of any of
    them in the same browser tab, they start empty instead of showing what the other one entered or loaded."""
    owner = scoped_key("mc", ctx)
    if st.session_state.get("mc_owner") == owner:
        return
    for key in [k for k in st.session_state if str(k) == "mc" or str(k).startswith("mc_")]:
        del st.session_state[key]
    st.session_state["mc_owner"] = owner


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    keep_to(ctx)
    _apply_pending()
    page_header(
        tr("finance.metrics_center.metrics_center"),
        tr("finance.metrics_center.work_out_the_numbers_that_matter"),
        eyebrow=finance_eyebrow(ctx),
    )
    if ctx is None:
        empty_state(tr("finance.metrics_center.no_business_selected"), tr("finance.metrics_center.you_are_not_a_member_of"))
        return
    show_flash()
    notice(
        tr("finance.metrics_center.calculator_results_depend_on_the_values"),
        title=tr("finance.metrics_center.how_this_works"),
        tone="info",
    )
    settings = _settings(services, ctx)
    tabs = st.tabs([str(c.label) for c in Category] + [str(SAVED_TAB)])
    for tab, category in zip(tabs, Category, strict=False):
        with tab:
            _category_tab(services, ctx, category, settings)
    with tabs[-1]:
        _saved_tab(services, ctx)
    _summary_section()
