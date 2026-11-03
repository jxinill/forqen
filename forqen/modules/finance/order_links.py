"""Finance's implementation of the shared port `forqen.services.order_links`: clearing invoice links to deleted orders."""

from __future__ import annotations

from forqen.i18n import tr

from collections.abc import Collection

from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from .repository import FinanceRepository


class FinanceOrderLinks:
    def unlink_orders(self, ctx: BusinessContext, order_ids: Collection[int]) -> int:
        # Deleting a sales import (Sales edit) must be able to clear the links; Finance editors may too.
        ctx.require_any(Permission.SALES_EDIT, Permission.FINANCE_EDIT, message=tr("finance.order_links.your_role_does_not_allow_you"))  # fmt: skip
        return ctx.repository(FinanceRepository).clear_order_links(order_ids)


__all__ = ["FinanceOrderLinks"]
