from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel


class BriefingSourceStatus(BaseModel):
    id: str
    label: str
    type: str
    enabled: bool
    item_count: int
    last_fetched_at: datetime | None = None
    status: str
    age_hours: float | None = None


def summarize_source_status(
    source_id: str,
    label: str,
    source_type: str,
    enabled: bool,
    item_count: int,
    last_fetched_at: datetime | None,
    stale_after_hours: int,
    now: datetime | None = None,
) -> BriefingSourceStatus:
    now_utc = now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)
    age_hours: float | None = None
    if last_fetched_at is not None:
        age_hours = (
            now_utc - last_fetched_at.astimezone(timezone.utc)
        ).total_seconds() / 3600

    if not enabled:
        status = "disabled"
    elif item_count == 0 or last_fetched_at is None:
        status = "silent"
    elif age_hours is not None and age_hours > stale_after_hours:
        status = "stale"
    else:
        status = "active"

    return BriefingSourceStatus(
        id=source_id,
        label=label,
        type=source_type,
        enabled=enabled,
        item_count=item_count,
        last_fetched_at=last_fetched_at,
        status=status,
        age_hours=age_hours,
    )
