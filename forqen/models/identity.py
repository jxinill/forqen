"""Users, roles and permissions.

Access is granted per business through a membership with one role. Each role maps to a
fixed set of permissions; anything not listed is denied.
"""

from __future__ import annotations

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
    Permission.BUSINESS_VIEW: "view the business profile",
    Permission.BUSINESS_EDIT: "edit the business profile",
    Permission.MEMBERS_MANAGE: "manage team members",
    Permission.AUDIT_VIEW: "view the activity log",
    Permission.FINANCE_VIEW: "view finance data",
    Permission.FINANCE_EDIT: "edit finance data",
    Permission.FINANCE_PACK: "download the CA pack",
    Permission.SALES_VIEW: "view sales data",
    Permission.SALES_EDIT: "edit sales data",
    Permission.INVENTORY_VIEW: "view inventory data",
    Permission.INVENTORY_EDIT: "edit inventory data",
    Permission.ADMIN_VIEW: "view staff, tasks and reminders",
    Permission.ADMIN_EDIT: "edit staff, tasks and reminders",
    Permission.PAYROLL_VIEW: "view pay, advances and payslips",
    Permission.PAYROLL_EDIT: "change pay, advances and payroll",
    Permission.DATA_CONTROL: "export or delete the business and choose its AI settings",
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


_FINANCE_ACCESS = "Finance access includes all payments, including salary payments."
ROLE_DESCRIPTIONS: dict[Role, str] = {
    Role.OWNER: f"Sees and changes everything: all modules, pay and advances, members, export and deletion. {_FINANCE_ACCESS}",
    Role.ADMIN: "Sees Finance, Sales and Inventory, runs staff, attendance, tasks and reminders, and edits the business profile. "
                f"Does not see individual pay, advances or payslips. {_FINANCE_ACCESS}",
    Role.ACCOUNTANT: "Sees and edits Finance, Sales, Inventory and payroll, including individual pay and advances, and downloads the CA pack. Sees staff, "
                     f"tasks and reminders. {_FINANCE_ACCESS}",
    Role.VIEWER: f"Sees figures in Finance, Sales, Inventory and Admin, and changes nothing. Does not see individual pay, advances or payslips. {_FINANCE_ACCESS}",
}  # fmt: skip


def role_has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


@dataclass(frozen=True)
class User:
    id: str
    email: str
    display_name: str

    @property
    def first_name(self) -> str:
        return self.display_name.split()[0] if self.display_name.strip() else self.email


@dataclass(frozen=True)
class Membership:
    user_id: str
    business_id: str
    role: Role
