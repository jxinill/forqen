"""Users, roles and permissions.

Access is granted per business through a membership with one role. Each role maps to a
fixed set of permissions; anything not listed is denied.
"""

from __future__ import annotations

from forqen.i18n import lt


from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    ACCOUNTANT = "accountant"
    VIEWER = "viewer"

    @property
    def label(self) -> str:
        return self.value.title()


class Permission(StrEnum):
    BUSINESS_VIEW = "business:view"
    BUSINESS_EDIT = "business:edit"
    MEMBERS_MANAGE = "members:manage"
    AUDIT_VIEW = "audit:view"
    FINANCE_VIEW = "finance:view"
    FINANCE_EDIT = "finance:edit"
    FINANCE_PACK = "finance:pack"  # Owner and Accountant: download the CA pack (every finance record of a period)
    SALES_VIEW = "sales:view"
    SALES_EDIT = "sales:edit"
    INVENTORY_VIEW = "inventory:view"
    INVENTORY_EDIT = "inventory:edit"
    ADMIN_VIEW = "admin:view"  # staff directory, tasks and reminders
    ADMIN_EDIT = "admin:edit"
    PAYROLL_VIEW = "payroll:view"  # Owner and Accountant: pay, advances and payslips
    PAYROLL_EDIT = "payroll:edit"
    DATA_CONTROL = "data:control"  # Owner only: export or delete the business, choose its AI and name-sharing settings

    @property
    def label(self) -> str:
        return _PERMISSION_LABELS[self]

    @property
    def is_view(self) -> bool:
        """Reading, not changing: checked against the role the request started with (each page run starts fresh)."""
        return self.value.endswith(":view")


_PERMISSION_LABELS = {
    Permission.BUSINESS_VIEW: lt("models.identity.view_the_business_profile"),
    Permission.BUSINESS_EDIT: lt("models.identity.edit_the_business_profile"),
    Permission.MEMBERS_MANAGE: lt("models.identity.manage_team_members"),
    Permission.AUDIT_VIEW: lt("models.identity.view_the_activity_log"),
    Permission.FINANCE_VIEW: lt("models.identity.view_finance_data"),
    Permission.FINANCE_EDIT: lt("models.identity.edit_finance_data"),
    Permission.FINANCE_PACK: lt("models.identity.download_the_ca_pack"),
    Permission.SALES_VIEW: lt("models.identity.view_sales_data"),
    Permission.SALES_EDIT: lt("models.identity.edit_sales_data"),
    Permission.INVENTORY_VIEW: lt("models.identity.view_inventory_data"),
    Permission.INVENTORY_EDIT: lt("models.identity.edit_inventory_data"),
    Permission.ADMIN_VIEW: lt("models.identity.view_staff_tasks_and_reminders"),
    Permission.ADMIN_EDIT: lt("models.identity.edit_staff_tasks_and_reminders"),
    Permission.PAYROLL_VIEW: lt("models.identity.view_pay_advances_and_payslips"),
    Permission.PAYROLL_EDIT: lt("models.identity.change_pay_advances_and_payroll"),
    Permission.DATA_CONTROL: lt("models.identity.export_or_delete_the_business_and"),
}

# Only Owners manage team members (invites, roles, removal, password resets) since Phase 4.0.
ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.ADMIN: frozenset(
        {
            Permission.BUSINESS_VIEW,
            Permission.BUSINESS_EDIT,
            Permission.AUDIT_VIEW,
            Permission.FINANCE_VIEW,
            Permission.SALES_VIEW,
            Permission.INVENTORY_VIEW,
            Permission.ADMIN_VIEW,
            Permission.ADMIN_EDIT,  # Admins run the office: staff, tasks and reminders
        }
    ),
    Role.ACCOUNTANT: frozenset(
        {
            Permission.BUSINESS_VIEW,
            Permission.AUDIT_VIEW,
            Permission.FINANCE_VIEW,
            Permission.FINANCE_EDIT,
            Permission.FINANCE_PACK,
            Permission.SALES_VIEW,
            Permission.SALES_EDIT,
            Permission.INVENTORY_VIEW,
            Permission.INVENTORY_EDIT,
            Permission.ADMIN_VIEW,
            Permission.PAYROLL_VIEW,
            Permission.PAYROLL_EDIT,
        }
    ),
    Role.VIEWER: frozenset({Permission.BUSINESS_VIEW, Permission.FINANCE_VIEW, Permission.SALES_VIEW, Permission.INVENTORY_VIEW,
                            Permission.ADMIN_VIEW}),  # fmt: skip
}


_FINANCE_ACCESS = lt("models.identity.finance_access_includes_all_payments_includi")
ROLE_DESCRIPTIONS: dict[Role, str] = {
    Role.OWNER: lt("models.identity.sees_and_changes_everything_all_modules", FINANCE_ACCESS=_FINANCE_ACCESS),
    Role.ADMIN: lt("models.identity.sees_finance_sales_and_inventory_runs", FINANCE_ACCESS=_FINANCE_ACCESS),
    Role.ACCOUNTANT: lt("models.identity.sees_and_edits_finance_sales_inventory", FINANCE_ACCESS=_FINANCE_ACCESS),
    Role.VIEWER: lt("models.identity.sees_figures_in_finance_sales_inventory", FINANCE_ACCESS=_FINANCE_ACCESS),
}  # fmt: skip


def role_has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


APPEARANCES = ("light", "dark", "system")


@dataclass(frozen=True)
class User:
    id: str
    email: str
    display_name: str
    language: str = ""  # "" means the business's default
    appearance: str = "light"  # light, dark or system (follow the device); DESIGN.md: light is the default

    @property
    def first_name(self) -> str:
        return self.display_name.split()[0] if self.display_name.strip() else self.email


@dataclass(frozen=True)
class Membership:
    user_id: str
    business_id: str
    role: Role
