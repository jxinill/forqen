"""Synthetic Admin DEMO DATA: staff, tasks and reminders for Demo Traders and Demo Spice Kitchen, dated relative to the
demo date so there is always something overdue, due today and coming up. Deterministic (no randomness). Demo New Shop
gets nothing. With sentinels, one unmistakable staff member, task and reminder per profile (tenant isolation tests).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

from forqen.modules.admin.calculations import next_occurrence
from forqen.modules.admin.models import LinkKind, Priority, ReminderDraft, Repeat, StaffDraft, TaskDraft
from forqen.modules.admin.service import DemoReminder, DemoTask

from .profiles import DemoProfile



@dataclass(frozen=True)
class AdminDemo:
    staff: tuple[StaffDraft, ...] = ()
    tasks: tuple[DemoTask, ...] = ()
    reminders: tuple[DemoReminder, ...] = ()


def _task(title: str, who: str | None, due: int | None, as_of: date, *, high: bool = False, notes: str = "",
          link: tuple[LinkKind, str] | None = None, done: int | None = None, owner: bool = False) -> DemoTask:  # fmt: skip
    draft = TaskDraft(title, notes, None, None, as_of + timedelta(days=due) if due is not None else None,
                      Priority.HIGH if high else Priority.NORMAL, link[0] if link else None, 0 if link else None)  # fmt: skip
    return DemoTask(draft, None if owner else who, link[1] if link else None, as_of + timedelta(days=done) if done is not None else None,
                    assign_to_loader=owner)  # fmt: skip


def _repeating(title: str, first: date, repeat: Repeat, as_of: date, *, notes: str = "", overdue: bool = False,
               day: int | None = None) -> list[DemoReminder]:  # fmt: skip
    """The last occurrence before the demo date (done, unless `overdue`) and, when it was done, the next one (open)."""
    previous, due = None, first
    while due < as_of:
        previous, due = due, next_occurrence(due, repeat, repeat_day=day or first.day, anchor=first)
    out = []
    if previous is not None:
        out.append(DemoReminder(ReminderDraft(title, previous, repeat, notes, day), None if overdue else previous))
    if previous is None or not overdue:
        out.append(DemoReminder(ReminderDraft(title, due, repeat, notes, day)))
    return out


def _monthly(title: str, day: int, as_of: date, **kw) -> list[DemoReminder]:
    """A monthly reminder on `day` (the month's last day when shorter), starting the month before the demo date."""
    year, month = (as_of.year - 1, 12) if as_of.month == 1 else (as_of.year, as_of.month - 1)
    first = date(year, month, min(day, calendar.monthrange(year, month)[1]))
    return _repeating(title, first, Repeat.MONTHLY, as_of, day=day, **kw)


def _traders(as_of: date) -> AdminDemo:
    staff = (
        StaffDraft("Ramesh Kulkarni", "Accounts", "98220 41736", date(2019, 6, 3)),
        StaffDraft("Sunita Deshpande", "Sales executive", "98603 22154", date(2021, 2, 15)),
        StaffDraft("Imran Shaikh", "Sales executive", "97640 88213", date(2023, 8, 1)),
        StaffDraft("Prakash Jadhav", "Warehouse in-charge", "98505 17420", date(2018, 11, 12)),
        StaffDraft("Ganesh Pawar", "Warehouse helper", "", date(2024, 4, 22)),
        StaffDraft("Santosh More", "Delivery driver", "99210 56073", date(2020, 9, 7)),
        StaffDraft("Vijay Bhosale", "Delivery driver", "", date(2022, 1, 10), active=False),
    )
    c, s, p = LinkKind.CUSTOMER, LinkKind.SUPPLIER, LinkKind.PRODUCT
    tasks = (
        _task("Follow up overdue invoices with Patil Construction", "Ramesh Kulkarni", -6, as_of, high=True,
              link=(c, "Patil Construction Co."), notes="Three invoices unpaid; ask for a part payment this week."),
        _task("Call Sai Builders about the September payment", "Sunita Deshpande", -2, as_of, link=(c, "Sai Builders & Developers")),
        _task("Send September GST invoices to the CA", "Ramesh Kulkarni", -1, as_of),
        _task("Count LED panels before the Diwali rush", "Ganesh Pawar", 0, as_of, link=(p, "LED panel 12W")),
        _task("Collect cheque from Deccan Switchgear Traders", "Santosh More", 0, as_of, link=(c, "Deccan Switchgear Traders")),
        _task("Confirm Diwali stock delivery date with Rajhans Lighting", "Prakash Jadhav", 2, as_of, high=True,
              link=(s, "Rajhans Lighting Co.")),
        _task("Update the price list with festive offers", "Sunita Deshpande", 1, as_of),
        _task("Book an extra tempo for Diwali deliveries", "Santosh More", 4, as_of),
        _task("Ask Jyoti Switchgear about the MCB price change", "Imran Shaikh", 6, as_of, link=(s, "Jyoti Switchgear Industries")),
        _task("Review credit limit for Kothrud Hardware Mart", None, 9, as_of, owner=True, link=(c, "Kothrud Hardware Mart")),
        _task("Relabel the warehouse racks", "Ganesh Pawar", None, as_of),
        _task("Pay advance to Vidyut Cables", "Ramesh Kulkarni", -3, as_of, done=-3, link=(s, "Vidyut Cables Pvt. Ltd.")),
        _task("Unload the Diwali consignment from Vidyut Cables", "Prakash Jadhav", -6, as_of, done=-5),
        _task("Deliver order to Shree Ganesh Electricals", "Santosh More", -2, as_of, done=-2, link=(c, "Shree Ganesh Electricals")),
    )  # fmt: skip
    reminders = (
        *_monthly("Shop and godown rent", 5, as_of, notes="Transfer to landlord's account"),
        *_monthly("Electricity bill (MSEDCL)", 18, as_of),
        *_monthly("Staff salary day", 1, as_of),
        *_monthly("GSTR-3B filing", 20, as_of, overdue=as_of.day > 20),
        *_repeating("Trade licence renewal", date(as_of.year, 3, 31) if as_of < date(as_of.year, 3, 31) else date(as_of.year + 1, 3, 31),
                    Repeat.YEARLY, as_of),
        *_repeating("Fire extinguisher refill", date(as_of.year - 1, 11, 15), Repeat.YEARLY, as_of),
    )  # fmt: skip
    return AdminDemo(staff, tasks, reminders)


def _kitchen(as_of: date) -> AdminDemo:
    staff = (
        StaffDraft("Mahesh Gowda", "Head cook", "98450 13372", date(2017, 7, 1)),
        StaffDraft("Lakshmi Naik", "Cook", "", date(2020, 3, 16)),
        StaffDraft("Abdul Rahman", "Tandoor cook", "99016 40281", date(2022, 10, 3)),
        StaffDraft("Ravi Hegde", "Kitchen helper", "", date(2024, 6, 10)),
        StaffDraft("Shanthamma", "Kitchen helper", "", date(2019, 1, 7)),
        StaffDraft("Manjunath", "Delivery", "97412 90538", date(2023, 5, 22)),
        StaffDraft("Kiran Shetty", "Delivery", "", date(2025, 2, 3)),
        StaffDraft("Divya Rao", "Cashier", "96635 21047", date(2021, 11, 1)),
        StaffDraft("Suresh B", "Kitchen helper", "", date(2023, 1, 9), active=False),
    )
    s, p = LinkKind.SUPPLIER, LinkKind.PRODUCT
    monday = as_of - timedelta(days=as_of.weekday())
    tasks = (
        _task("Book two commercial gas cylinders", "Mahesh Gowda", 1, as_of, high=True, link=(s, "Sri Lakshmi Gas Agency")),
        _task("Deep clean the exhaust hood and chimney", "Ravi Hegde", -3, as_of, high=True),
        _task("Fix the leaking tap in the wash area", "Shanthamma", -1, as_of),
        _task("Check paneer quality with the dairy", "Lakshmi Naik", 0, as_of, link=(p, "Paneer")),
        _task("Order takeaway packaging", "Divya Rao", 3, as_of, link=(s, "EcoPack Bengaluru")),
        _task("Add winter specials to the menu", "Mahesh Gowda", 7, as_of),
        _task("Update menu prices on the delivery apps", "Divya Rao", 2, as_of),
        _task("Train the new helper on the hygiene checklist", None, 5, as_of, owner=True),
        _task("Service the delivery scooter", "Manjunath", 0, as_of),
        _task("Repaint the dining area signboard", None, None, as_of),
        _task("Pest control visit", "Shanthamma", -4, as_of, done=-4),
        _task("Deep clean the cold storage", "Ravi Hegde", -8, as_of, done=-7),
        _task("Change the tandoor clay lining", "Abdul Rahman", -12, as_of, done=-11),
    )  # fmt: skip
    fssai = date(as_of.year, 12, 15) if as_of < date(as_of.year, 12, 15) else date(as_of.year + 1, 12, 15)
    reminders = (
        *_repeating("Weekly vegetable order", monday - timedelta(days=7), Repeat.WEEKLY, as_of),
        *_monthly("Restaurant rent", 3, as_of),
        *_monthly("Electricity bill (BESCOM)", 12, as_of),
        *_monthly("Staff salary day", 31, as_of, notes="Paid on the last day of the month"),
        *_repeating("FSSAI licence renewal", fssai, Repeat.YEARLY, as_of),
        *_repeating("Gas pipeline safety check", date(as_of.year - 1, 10, 20), Repeat.YEARLY, as_of),
    )  # fmt: skip
    return AdminDemo(staff, tasks, reminders)


def admin_demo(profile: DemoProfile | str, as_of: date, *, include_sentinels: bool = False) -> AdminDemo:
    demo = _traders(as_of) if DemoProfile(profile) is DemoProfile.TRADERS else _kitchen(as_of)
    if not include_sentinels:
        return demo
    mark = DemoProfile(profile).sentinel
    return AdminDemo(
        (*demo.staff, StaffDraft(f"{mark} Staff", f"{mark} job")),
        (*demo.tasks, _task(f"{mark} task", f"{mark} Staff", 1, as_of, notes=f"{mark} note")),
        (*demo.reminders, DemoReminder(ReminderDraft(f"{mark} reminder", as_of + timedelta(days=2)))),
    )


__all__ = ["AdminDemo", "admin_demo"]
