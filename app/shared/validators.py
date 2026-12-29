"""Common validation and formatting helpers independent of business modules."""

import uuid
from decimal import Decimal, ROUND_HALF_UP

from app.core.exceptions import UnauthorizedError

DAYS_OF_WEEK_MAP = {
    1: "MONDAY",
    2: "TUESDAY",
    3: "WEDNESDAY",
    4: "THURSDAY",
    5: "FRIDAY",
    6: "SATURDAY",
    7: "SUNDAY",
}


def round_currency(value: Decimal) -> Decimal:
    """Round monetary decimals to 2 decimal places using banker-safe HALF_UP."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def normalize_email(email: str) -> str:
    """Normalize email addresses consistently across auth, users, and profiles."""
    return email.strip().lower()


def parse_uuid(value: str, error_detail: str = "Invalid UUID format") -> uuid.UUID:
    """Parse UUID string or raise domain UnauthorizedError."""
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError):
        raise UnauthorizedError(detail=error_detail)


def format_day_of_week(val: int | str) -> str:
    """Format weekday integers (1-7) or names into uppercase day names."""
    if isinstance(val, int):
        return DAYS_OF_WEEK_MAP.get(val, f"DAY {val}")
    try:
        ival = int(val)
        return DAYS_OF_WEEK_MAP.get(ival, f"DAY {ival}")
    except (ValueError, TypeError):
        return str(val).upper()
