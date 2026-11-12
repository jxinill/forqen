"""Proactive alerts: the shared core. Modules declare their rules (an AlertManifest each, built in the module's
alert_rules.py); the app factory hands the manifests to the AlertCenter, which never names a module.

Rules:
* A rule is deterministic: it reads the module's existing calculations (read only) and returns alerts, each with a
  plain-language statement of the rule, the figures it is based on and a link to the page where the owner can act.
* Every alert has a stable key (rule and subject), so the same condition shows once. When the condition clears, the
  alert resolves itself and stays in the history for 30 days.
* Snooze hides an alert for 1 day or 1 week. Dismiss hides it until it changes materially: its category changes (for
  example another invoice crosses a threshold, or the shortfall moves below zero) or its amount grows by more than 10%.
  Both are per business and in the activity log.
* Each rule can be turned off and its thresholds edited per business; the defaults are stated with the rule.
* A user sees only alerts of modules they may view. Alerts are worked out when a page loads and kept until the
  business's records change (the data revision counter), so pages are not slowed down. In the app only: nothing is
  sent anywhere.
"""

from __future__ import annotations

from forqen.i18n import current_language, tr

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import IntEnum

from forqen.data.alerts import AlertRepository, HistoryEntry
from forqen.data.database import Database
from forqen.errors import NotFoundError, ValidationError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

log = logging.getLogger(__name__)
MATERIAL_GROWTH = 0.10  # a dismissed alert comes back when its amount grows by more than this share
SNOOZE_DAYS = {"1 day": 1, "1 week": 7}
HISTORY_DAYS = 30
MAX_KEPT = 256  # rule results kept at once (business, reader, rule, revision, day, language)


class Severity(IntEnum):
    URGENT = 0
    IMPORTANT = 1
    INFO = 2

    @property
    def label(self) -> str:
        return (tr("services.alerts.urgent"), tr("services.alerts.important"), tr("services.alerts.for_your_information"))[self.value]


@dataclass(frozen=True)
class Threshold:
    key: str
    label: str
    default: int
    unit: str  # "days", "percent" or "rupees"
    minimum: int = 0
    maximum: int = 10_000_000


@dataclass(frozen=True)
class Alert:
    key: str  # stable: the rule and the subject (customer, category, ...)
    rule_id: str
    module: str
    severity: Severity
    title: str
    detail: str
    figures: tuple[tuple[str, str], ...]  # (label, value) the alert is based on
    link: tuple[str, str]  # (page url path, label)
    category: str = ""  # what kind of situation it is; a change brings back a dismissed alert
    amount: int = 0  # how big it is (paise or a count); growth by more than 10% brings back a dismissed alert
    private: bool = False  # text the user wrote (task and reminder titles): shown on screen only, never sent to AI
    statement: str = ""  # the rule in plain language, with this business's thresholds (filled in by the AlertCenter)
    parties: tuple[tuple[str, str], ...] = ()  # (name, "Customer" | "Supplier" | "Party") in the text: replaced for an AI

    @property
    def signature(self) -> str:
        return f"{self.category}#{self.amount}"


Evaluate = Callable[[BusinessContext, Mapping[str, int]], list[Alert]]


@dataclass(frozen=True)
class AlertRule:
    id: str  # "<module>.<rule>"
    name: str
    statement: str  # plain language, with {threshold_key} placeholders filled in from this business's settings
    view_permission: Permission
    evaluate: Evaluate
    thresholds: tuple[Threshold, ...] = ()

    @property
    def module(self) -> str:
        return self.id.split(".", 1)[0]

    def describe(self, values: Mapping[str, int]) -> str:
        return self.statement.format(**{k: f"{v:,}" for k, v in values.items()})


@dataclass(frozen=True)
class AlertManifest:
    module: str  # the module's id, as in its assistant manifest
    name: str  # "Finance"
    rules: tuple[AlertRule, ...]


@dataclass(frozen=True)
class RuleSetting:
    rule: AlertRule
    enabled: bool
    values: dict[str, int]  # every threshold: the business's value or the default
    edited: frozenset[str] = field(default_factory=frozenset)  # thresholds that differ from the default


@dataclass(frozen=True)
class InboxEntry:
    """One active alert in the bell panel: since when its condition has held, and whether this person has read it."""

    alert: Alert
    since: date
    read: bool


@dataclass(frozen=True)
class Inbox:
    entries: tuple[InboxEntry, ...]  # newest first, then most severe

    @property
    def unread(self) -> int:
        return sum(1 for e in self.entries if not e.read)


@dataclass(frozen=True)
class AlertView:
    """What a user sees: the active alerts (snoozed and dismissed left out) and how many are hidden."""

    active: tuple[Alert, ...]
    snoozed: int
    dismissed: int


def _material_change(stored: str, alert: Alert) -> bool:
    category, _, amount = stored.rpartition("#")
    try:
        before = int(amount)
    except ValueError:
        return True
    return category != alert.category or alert.amount > before * (1 + MATERIAL_GROWTH)


class AlertCenter:
    def __init__(self, manifests: Sequence[AlertManifest], db: Database, clock: Callable[[], date] = date.today) -> None:
        self._manifests = tuple(manifests)
        self._db = db
        self._clock = clock
        self._kept: OrderedDict[tuple, list[Alert]] = OrderedDict()
        self._lock = threading.Lock()
        ids = [r.id for m in self._manifests for r in m.rules]
        if len(ids) != len(set(ids)):
            raise ValueError(tr("services.alerts.alert_rule_ids_must_be_unique"))

    def today(self) -> date:
        return self._clock()

    def manifests(self) -> tuple[AlertManifest, ...]:
        return self._manifests

    def rules(self) -> list[AlertRule]:
        return [r for m in self._manifests for r in m.rules]

    def _rule(self, rule_id: str) -> AlertRule:
        found = next((r for r in self.rules() if r.id == rule_id), None)
        if found is None:
            raise NotFoundError(tr("services.alerts.unknown_alert_rule"))
        return found

    # ------------------------------------------------------------------ settings

    def settings(self, ctx: BusinessContext) -> list[RuleSetting]:
        ctx.require(Permission.BUSINESS_VIEW)
        stored = ctx.repository(AlertRepository).settings()
        out = []
        for rule in self.rules():
            s = stored.get(rule.id)
            values = {t.key: t.default for t in rule.thresholds}
            if s:
                values.update({k: v for k, v in s.thresholds.items() if k in values})
            out.append(RuleSetting(rule, s.enabled if s else True, values,
                                   frozenset(t.key for t in rule.thresholds if values[t.key] != t.default)))  # fmt: skip
        return out

    def save_setting(self, ctx: BusinessContext, rule_id: str, *, enabled: bool, thresholds: Mapping[str, int]) -> None:
        """Turn a rule on or off and set its thresholds (Owner and Admin: business settings)."""
        ctx.require(Permission.BUSINESS_EDIT)
        rule = self._rule(rule_id)
        clean = {}
        for t in rule.thresholds:
            value = int(thresholds.get(t.key, t.default))
            if not t.minimum <= value <= t.maximum:
                raise ValidationError(tr("services.alerts.must_be_between_and", label=t.label, minimum=t.minimum, maximum=t.maximum))
            if value != t.default:
                clean[t.key] = value
        ctx.repository(AlertRepository).save_setting(rule_id, enabled, clean, ctx.principal.user.id)
        changed = ", ".join(f"{t.label} {clean[t.key]:,}" for t in rule.thresholds if t.key in clean) or "default thresholds"
        ctx.audit_log().record("alerts.settings", user_id=ctx.principal.user.id,
                               details=f"Alert “{rule.name}” turned {'on' if enabled else 'off'}; {changed}.")  # fmt: skip

    # ------------------------------------------------------------------ evaluating

    def cache_key(self, ctx: BusinessContext, setting: RuleSetting, stamp: Hashable) -> tuple:
        """What a kept result depends on: the business, the reader (their user and role: a rule reads records through the
        module services, which check the reader's permissions), the rule and its thresholds, the records' revision, the
        day, and the language (an alert's title and figures are written in the reader's language when the rule runs)."""
        return (self._db.description, ctx.business.id, ctx.principal.user.id, ctx.role.value, setting.rule.id,
                tuple(sorted(setting.values.items())), stamp, self.today(), current_language())  # fmt: skip

    def _evaluate(self, ctx: BusinessContext, setting: RuleSetting) -> list[Alert]:
        """One rule's alerts, kept until the business's records change or the day changes."""
        stamp = self._db.change_stamp()
        key = self.cache_key(ctx, setting, stamp)
        if stamp is not None:
            with self._lock:
                if key in self._kept:
                    self._kept.move_to_end(key)
                    return list(self._kept[key])
        try:
            found = setting.rule.evaluate(ctx, setting.values)
        except Exception:  # an alert rule must never break a page: it is logged and left out
            log.exception("Alert rule %s failed", setting.rule.id)
            return []
        statement = setting.rule.describe(setting.values)
        found = [Alert(**{**a.__dict__, "statement": statement}) for a in found]
        if stamp is not None:
            with self._lock:
                self._kept[key] = found
                while len(self._kept) > MAX_KEPT:
                    self._kept.popitem(last=False)
        return list(found)

    def current(self, ctx: BusinessContext, modules: set[str] | None = None) -> list[Alert]:
        """Every alert the rules find now that this user may see (snoozed and dismissed ones included), most severe first.
        Also keeps the history: new alerts opened, cleared ones resolved."""
        visible = [s for s in self.settings(ctx) if ctx.can(s.rule.view_permission) and (modules is None or s.rule.module in modules)]
        alerts: dict[str, Alert] = {}
        for setting in visible:
            if setting.enabled:
                for a in self._evaluate(ctx, setting):
                    alerts.setdefault(a.key, a)
        self._record(ctx, alerts, {s.rule.id for s in visible})
        return sorted(alerts.values(), key=lambda a: (a.severity, a.module, a.title))

    def _record(self, ctx: BusinessContext, alerts: dict[str, Alert], rule_ids: set[str]) -> None:
        repo = ctx.repository(AlertRepository)
        open_rows = repo.open_history()
        opened = [(a.key, a.module, a.severity.name.lower(), a.title) for k, a in alerts.items() if k not in open_rows]
        seen = [i for k, i in open_rows.items() if k in alerts]
        resolved = [i for k, i in open_rows.items() if k not in alerts and k.split(":", 1)[0] in rule_ids]
        repo.record(opened=opened, seen=seen, resolved=resolved)
        if resolved:  # a resolved alert starts fresh next time: its snooze or dismissal no longer applies
            repo.clear_states([k for k, i in open_rows.items() if i in set(resolved)])

    def view(self, ctx: BusinessContext, modules: set[str] | None = None) -> AlertView:
        today = self.today()
        states = ctx.repository(AlertRepository).states()
        active, snoozed, dismissed, stale = [], 0, 0, []
        for alert in self.current(ctx, modules):
            state = states.get(alert.key)
            if state and state.state == "snoozed" and state.until and today < state.until:
                snoozed += 1
            elif state and state.state == "dismissed" and not _material_change(state.signature, alert):
                dismissed += 1
            else:
                if state:
                    stale.append(alert.key)  # the snooze ran out or the alert changed materially
                active.append(alert)
        ctx.repository(AlertRepository).clear_states(stale)
        return AlertView(tuple(active), snoozed, dismissed)

    # ------------------------------------------------------------------ read state (the bell's dot and badge)

    def inbox(self, ctx: BusinessContext, view: AlertView | None = None) -> Inbox:
        """The active alerts with since when each has held and whether this person has read it. Reading only clears the
        dot and the badge: an alert stays until its condition clears, or it is snoozed or dismissed."""
        view = view or self.view(ctx)
        repo = ctx.repository(AlertRepository)
        since = repo.open_since()
        read = repo.read_ids(ctx.principal.user.id)
        entries = []
        for alert in view.active:
            row, first = since.get(alert.key, (None, ""))
            day = date.fromisoformat(first[:10]) if first else self.today()
            entries.append(InboxEntry(alert, day, row is not None and row in read))
        entries.sort(key=lambda e: (-e.since.toordinal(), e.alert.severity, e.alert.title))
        return Inbox(tuple(entries))

    def mark_read(self, ctx: BusinessContext, keys: Sequence[str]) -> None:
        """Mark these active alerts read for this person (other people keep their own read state)."""
        self.current(ctx)  # every active alert has its history row (the occurrence that is read)
        since = ctx.repository(AlertRepository).open_since()
        ctx.repository(AlertRepository).mark_read(ctx.principal.user.id, [since[k][0] for k in keys if k in since])

    def mark_all_read(self, ctx: BusinessContext) -> None:
        self.mark_read(ctx, [e.alert.key for e in self.inbox(ctx).entries])

    def history(self, ctx: BusinessContext, days: int = HISTORY_DAYS) -> list[HistoryEntry]:
        """Alerts resolved in the last `days` days, of modules this user may see."""
        modules = {s.rule.module for s in self.settings(ctx) if ctx.can(s.rule.view_permission)}
        return [h for h in ctx.repository(AlertRepository).resolved_since(days) if h.module in modules]

    # ------------------------------------------------------------------ snooze and dismiss

    def _find(self, ctx: BusinessContext, key: str) -> Alert:
        found = next((a for a in self.current(ctx) if a.key == key), None)
        if found is None:
            raise NotFoundError(tr("services.alerts.that_alert_is_no_longer_active"))
        return found

    def snooze(self, ctx: BusinessContext, key: str, days: int) -> None:
        if days not in SNOOZE_DAYS.values():
            raise ValidationError(tr("services.alerts.snooze_for_1_day_or_1"))
        alert = self._find(ctx, key)
        until = self.today() + timedelta(days=days)
        ctx.repository(AlertRepository).set_state(key, "snoozed", until=until, signature=alert.signature, user_id=ctx.principal.user.id)
        ctx.audit_log().record("alerts.snoozed", user_id=ctx.principal.user.id,
                               details=f"Snoozed the alert “{alert.title if not alert.private else 'Admin item'}” until {until:%d %b %Y}.")  # fmt: skip

    def dismiss(self, ctx: BusinessContext, key: str) -> None:
        alert = self._find(ctx, key)
        ctx.repository(AlertRepository).set_state(key, "dismissed", until=None, signature=alert.signature, user_id=ctx.principal.user.id)
        ctx.audit_log().record("alerts.dismissed", user_id=ctx.principal.user.id,
                               details=f"Dismissed the alert “{alert.title if not alert.private else 'Admin item'}” until it changes.")  # fmt: skip

    def forget(self) -> None:
        with self._lock:
            self._kept.clear()


__all__ = ["HISTORY_DAYS", "MATERIAL_GROWTH", "SNOOZE_DAYS", "Alert", "AlertCenter", "AlertManifest", "AlertRule", "AlertView", "Inbox", "InboxEntry",
           "RuleSetting", "Severity", "Threshold"]  # fmt: skip
