"""Spread extraction start times over a window. Pure and deterministic.

Times are local wall-clock times ("HH:MM") in a named time zone. They are never
converted to UTC here, so daylight-saving changes cannot alter the result.
"""

import re

from .errors import ProvisioningError

DEFAULT_INTERVAL_MINUTES = 1
DEFAULT_MAX_PER_WINDOW = 100
MINUTES_PER_DAY = 24 * 60
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class StaggerError(ProvisioningError):
    pass


def parse_hhmm(text: str) -> int:
    match = _HHMM.match(text)
    if not match:
        raise StaggerError(f"start time {text!r} must be HH:MM, 24-hour (00:00 to 23:59)")
    return int(match[1]) * 60 + int(match[2])


def format_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def compute_slots(
    account_ids: list[str],
    start: str,
    interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    max_per_window: int = DEFAULT_MAX_PER_WINDOW,
    *,
    window: str = "this dataset",
) -> dict[str, str]:
    """Give each account a start time: first at `start`, then one every `interval_minutes`.

    Accounts are ordered by id, so the result does not depend on discovery order.
    `max_per_window` is a ceiling, not a quota to fill. Exceeding it, or running
    past midnight, is an error rather than a silent truncation or overflow.
    """
    if interval_minutes < 1:
        raise StaggerError("interval_minutes must be at least 1")
    if max_per_window < 1:
        raise StaggerError("max_per_window must be at least 1")
    first = parse_hhmm(start)
    ordered = sorted(account_ids)
    if len(set(ordered)) != len(ordered):
        raise StaggerError(f"duplicate account ids in {window}")
    count = len(ordered)
    if count > max_per_window:
        raise StaggerError(
            f"{window} has {count} accounts but a window holds at most {max_per_window}. "
            "Nothing is truncated or moved to another window: run a separate run for the "
            "remaining accounts with its own start time."
        )
    last = first + (count - 1) * interval_minutes if count else first
    if last >= MINUTES_PER_DAY:
        raise StaggerError(
            f"{window}: {count} sources every {interval_minutes} min from {start} would run past "
            f"midnight (last start {format_hhmm(last % MINUTES_PER_DAY)} the next day). "
            "Use an earlier start time, a shorter interval or fewer accounts."
        )
    return {
        account_id: format_hhmm(first + i * interval_minutes)
        for i, account_id in enumerate(ordered)
    }
