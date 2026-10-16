"""Finance's implementation of the shared port `forqen.services.order_links`: clearing invoice links to deleted orders."""

from __future__ import annotations

from collections.abc import Collection

from forqen.errors import PermissionDeniedError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from .repository import FinanceRepository


class FinanceOrderLinks:
    def unlink_orders(self, ctx: BusinessContext, order_ids: Collection[int]) -> int:
        # Deleting a sales import (Sales edit) must be able to clear the links; Finance editors may too.
        if not (ctx.can(Permission.SALES_EDIT) or ctx.can(Permission.FINANCE_EDIT)):
            raise PermissionDeniedError(f"Your role ({ctx.role.label}) does not allow you to change invoice links.")
        return ctx.repository(FinanceRepository).clear_order_links(order_ids)


__all__ = ["FinanceOrderLinks"]
