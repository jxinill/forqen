"""Every cache keeps one business's, one person's and one role's results apart (Phase 8.1, part A).

The caches: the alerts' kept rule results (forqen/services/alerts.py), the records kept between page runs
(forqen/data/recent.py, by the data revision counter), the read cache of one page run or one assistant answer
(forqen/services/read_cache.py), and what a browser tab keeps between page runs: the assistant's conversation, the
document and statement imports, and the metrics calculator (forqen/frontend/state.py scoped_key).

Each check is written as a function that reports whether results were mixed up, and each has a companion test that runs
the same check against a deliberately broken cache (a key without the business or the reader, or a read that skips the
permission check), to prove the check would catch it."""

from __future__ import annotations

from dataclasses import fields, replace
from datetime import date

import pytest

from forqen.errors import PermissionDeniedError
from forqen.models.identity import Permission, Role
from forqen.services.alerts import Alert, AlertCenter, AlertManifest, AlertRule, Severity
from forqen.services.auth import BusinessContext
from forqen.services.read_cache import read_cache

TODAY = date(2026, 10, 31)
TRADERS, KITCHEN = "biz_demo_traders", "biz_demo_kitchen"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("cache_isolation") / "cache.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()
        services.finance._clock = lambda: TODAY
        services.inventory._clock = lambda: TODAY
        seed_demo_finance(services)
    finally:
        mp.undo()
    return services


def ctx_for(app, business=TRADERS, user="usr_demo_asha") -> BusinessContext:
    return app.access.open_business(app.auth.sign_in(user), business)


def readers(app) -> list[BusinessContext]:
    """Two businesses, and two roles (and two people) in the same business."""
    owner = ctx_for(app)  # Asha, Owner of Traders
    accountant = ctx_for(app, user="usr_demo_ravi")  # Ravi, Accountant of Traders
    viewer = replace(accountant, role=Role.VIEWER)  # the same person after their role was lowered
    kitchen = ctx_for(app, KITCHEN)  # Asha, Owner of Kitchen
    return [owner, accountant, viewer, kitchen]


class _Without(BusinessContext):
    """A reader whose role does not include one permission (for the checks that a cache never skips a permission)."""

    missing: Permission = Permission.FINANCE_VIEW

    def can(self, permission: Permission) -> bool:
        return permission is not self.missing and super().can(permission)

    def require(self, permission: Permission) -> None:
        if permission is self.missing:
            raise PermissionDeniedError("Not allowed in this test.")
        super().require(permission)


def without(ctx: BusinessContext, permission: Permission) -> BusinessContext:
    found = _Without(**{f.name: getattr(ctx, f.name) for f in fields(ctx)})
    object.__setattr__(found, "missing", permission)
    return found


# ---------------------------------------------------------------------------------------------- the alerts' kept results


def _probe_center(app) -> AlertCenter:
    """An alert centre with one rule whose alert names the business, the person and the role that ran it."""

    def evaluate(ctx, values):
        who = f"{ctx.business.id}|{ctx.principal.user.id}|{ctx.role.value}"
        return [Alert("probe.who:1", "probe.who", "probe", Severity.INFO, who, "", (), ("home", "Home"))]

    rule = AlertRule("probe.who", "Who ran me", "Who ran this rule.", Permission.BUSINESS_VIEW, evaluate)
    return AlertCenter([AlertManifest("probe", "Probe", (rule,))], app.db, clock=lambda: TODAY)


def alerts_mixed(center: AlertCenter, contexts: list[BusinessContext]) -> bool:
    """True when any reader got an alert that was worked out for another reader (asked twice: the second time the
    results are kept)."""
    for _ in range(2):
        for ctx in contexts:
            (alert,) = center.current(ctx)
            if alert.title != f"{ctx.business.id}|{ctx.principal.user.id}|{ctx.role.value}":
                return True
    return False


def test_kept_alerts_are_separate_per_business_person_and_role(app):
    center = _probe_center(app)
    assert not alerts_mixed(center, readers(app))
    keys = {center.cache_key(ctx, center.settings(ctx)[0], 1) for ctx in readers(app)}
    assert len(keys) == len(readers(app))


def test_companion_kept_alerts_check_catches_a_key_without_the_reader(app, monkeypatch):
    center = _probe_center(app)
    monkeypatch.setattr(center, "cache_key", lambda ctx, setting, stamp: (setting.rule.id, stamp))  # forgets who asked
    assert alerts_mixed(center, readers(app))


def test_companion_kept_alerts_check_catches_a_key_without_the_role(app, monkeypatch):
    center = _probe_center(app)
    monkeypatch.setattr(center, "cache_key", lambda ctx, setting, stamp: (ctx.business.id, ctx.principal.user.id, setting.rule.id, stamp))
    assert alerts_mixed(center, readers(app)[1:3])  # the same person, before and after their role changed


def test_real_alerts_follow_permissions_with_warm_results(app):
    """The real rules: an Owner's kept results are never shown to a reader without that module's permission."""
    owner = ctx_for(app)
    assert any(a.module == "finance" for a in app.alerts.current(owner))  # warm
    no_finance = without(owner, Permission.FINANCE_VIEW)
    assert not any(a.module == "finance" for a in app.alerts.current(no_finance))
    payroll_rules = {r.id for r in app.alerts.rules() if r.view_permission is Permission.PAYROLL_VIEW}
    assert payroll_rules
    no_payroll = without(owner, Permission.PAYROLL_VIEW)
    assert not any(a.rule_id in payroll_rules for a in app.alerts.current(no_payroll))


# ---------------------------------------------------------- records kept between page runs, by the data revision counter


def transactions_mixed(app, read=None) -> bool:
    read = read or app.finance.transactions
    seen = {}
    for _ in range(2):  # the second time, the records are kept
        for business in (TRADERS, KITCHEN):
            ids = {t.id for t in read(ctx_for(app, business))}
            if seen.setdefault(business, ids) != ids:
                return True
    return bool(seen[TRADERS] & seen[KITCHEN])


def kept_records_reach(app, read, permission: Permission) -> bool:
    """True when a reader without `permission` gets records that an Owner's read has just kept."""
    owner = ctx_for(app)
    read(owner)  # warm
    try:
        return bool(read(without(owner, permission)))
    except PermissionDeniedError:
        return False


def test_kept_records_are_separate_per_business(app):
    assert not transactions_mixed(app)
    owner, kitchen = ctx_for(app), ctx_for(app, KITCHEN)
    orders = {o.id for o in app.sales.orders(owner)}, {o.id for o in app.sales.orders(kitchen)}
    again = {o.id for o in app.sales.orders(owner)}, {o.id for o in app.sales.orders(kitchen)}
    assert orders == again and not orders[0] & orders[1]


def test_kept_records_need_the_permission_every_time(app):
    assert not kept_records_reach(app, app.finance.transactions, Permission.FINANCE_VIEW)
    assert not kept_records_reach(app, app.sales.orders, Permission.SALES_VIEW)


def test_kept_records_same_for_two_roles_that_may_both_see_them(app):
    """The records themselves do not depend on the role (a Viewer and an Owner see the same transactions)."""
    owner, accountant, viewer, _ = readers(app)
    assert {t.id for t in app.finance.transactions(owner)} == {t.id for t in app.finance.transactions(viewer)}
    assert {t.id for t in app.finance.transactions(accountant)} == {t.id for t in app.finance.transactions(owner)}


def test_companion_kept_records_check_catches_a_key_without_the_business(app, monkeypatch):
    import forqen.data.recent as recent
    import forqen.modules.finance.repository as repository

    real = recent.remembered
    monkeypatch.setattr(repository, "remembered", lambda db, key, load: real(db, ("broken", key[0]), load))
    recent.forget_all()
    try:
        assert transactions_mixed(app)
    finally:
        recent.forget_all()


def test_companion_kept_records_check_catches_a_read_that_skips_the_permission(app):
    assert kept_records_reach(app, app.finance._all_transactions, Permission.FINANCE_VIEW)  # the unchecked inside read


# ---------------------------------------------------------------- the read cache of one page run or one assistant answer


def test_one_run_cache_is_separate_per_business_and_checks_permissions(app):
    with read_cache():
        assert not transactions_mixed(app)
        assert not kept_records_reach(app, app.finance.transactions, Permission.FINANCE_VIEW)
        assert not kept_records_reach(app, app.sales.orders, Permission.SALES_VIEW)


def test_companion_one_run_cache_check_catches_a_key_without_the_business(app, monkeypatch):
    import forqen.modules.finance.service as service
    from forqen.services import read_cache as rc

    monkeypatch.setattr(service, "cached", lambda key, load: rc.cached(key[0], load))
    with read_cache():
        assert transactions_mixed(app)


def test_assistant_answers_are_separate_per_business(app):
    """An answer reads through the same caches; one business's answer never carries the other's figures."""
    question = "How much cash do I have?"
    traders = app.assistant.answer(ctx_for(app), question)
    kitchen = app.assistant.answer(ctx_for(app, KITCHEN), question)
    again = app.assistant.answer(ctx_for(app), question)
    assert traders.text == again.text and traders.text != kitchen.text


# ------------------------------------------------------------------------- what a browser tab keeps between page runs


def tab_store_mixed(key) -> bool:
    """True when two readers (another business, person or role) would share one kept conversation or import."""
    from types import SimpleNamespace

    def reader(business, user, role):
        return SimpleNamespace(business=SimpleNamespace(id=business), principal=SimpleNamespace(user=SimpleNamespace(id=user)),
                               role=role)  # fmt: skip

    people = [reader(TRADERS, "usr_demo_asha", Role.OWNER), reader(TRADERS, "usr_demo_ravi", Role.ACCOUNTANT),
              reader(TRADERS, "usr_demo_ravi", Role.VIEWER), reader(KITCHEN, "usr_demo_asha", Role.OWNER)]  # fmt: skip
    return len({key(p) for p in people}) != len(people)


def test_tab_stores_are_separate_per_business_person_and_role():
    from forqen.frontend.pages.assistant import chat_key
    from forqen.frontend.state import scoped_key

    assert not tab_store_mixed(chat_key)
    assert not tab_store_mixed(lambda c: scoped_key("fq_docs", c))
    assert not tab_store_mixed(lambda c: scoped_key("fin_import", c))


def test_companion_tab_store_check_catches_the_old_business_only_key():
    assert tab_store_mixed(lambda c: f"fq_chat_{c.business.id}")  # the key before Phase 8.1


def test_metrics_calculator_starts_empty_after_a_switch(app, monkeypatch):
    from types import SimpleNamespace

    import forqen.frontend.pages.finance.metrics_center as mc

    fake = SimpleNamespace(session_state={})
    monkeypatch.setattr(mc, "st", fake)
    owner, accountant, _, kitchen = readers(app)
    mc.keep_to(owner)
    fake.session_state.update({"mc": {"loaded": {"gross_margin": {"revenue": "100"}}}, "mc_currency": "INR"})
    mc.keep_to(owner)  # the same reader: kept
    assert fake.session_state["mc"]["loaded"]
    for other in (accountant, kitchen):
        mc.keep_to(other)
        assert "mc" not in fake.session_state and "mc_currency" not in fake.session_state
        fake.session_state["mc"] = {"loaded": {"x": {}}}
