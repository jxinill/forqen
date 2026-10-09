from datetime import date

import pytest

from forqen.modules.finance.service import FinanceService

TODAY = date(2026, 10, 9)


@pytest.fixture
def finance():
    return FinanceService(clock=lambda: TODAY)


@pytest.fixture
def owner_ctx(auth, access):
    """Asha owns Demo Traders (no finance data yet)."""
    return access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")


@pytest.fixture
def accountant_ctx(auth, access):
    return access.open_business(auth.sign_in("usr_demo_ravi"), "biz_demo_traders")


@pytest.fixture
def viewer_ctx(auth, access):
    return access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
