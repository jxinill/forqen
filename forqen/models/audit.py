"""Audit log entries — a record of actions taken within one business."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AuditEntry:
    id: int
    business_id: str
    user_id: str | None
    action: str
    details: str
    created_at: str
    actor_name: str | None = None
