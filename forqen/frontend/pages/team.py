"""Team (Team.dc.html): People, Attendance and Payroll."""

from __future__ import annotations

from forqen.app_factory import AppServices
from forqen.services.auth import BusinessContext

from .admin import attendance as attendance_page
from .admin import staff


def people(services: AppServices, ctx: BusinessContext | None) -> None:
    staff.render(services, ctx)


def people_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    return ""


def attendance(services: AppServices, ctx: BusinessContext | None) -> None:
    attendance_page.render(services, ctx)


__all__ = ["attendance", "people", "people_subtitle"]
