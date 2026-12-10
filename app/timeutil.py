import datetime as dt
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc


def to_utc(value: dt.datetime, tz_name: str) -> dt.datetime:
    """Waktu tanpa zona dianggap waktu lokal pengguna."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo(tz_name))
    return value.astimezone(UTC)


def to_local(value: dt.datetime, tz_name: str) -> dt.datetime:
    """Kolom dari DB yang naive (mis. SQLite) dianggap UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(ZoneInfo(tz_name))


def month_bounds(year: int, month: int, tz_name: str) -> tuple[dt.datetime, dt.datetime]:
    tz = ZoneInfo(tz_name)
    start = dt.datetime(year, month, 1, tzinfo=tz)
    end = dt.datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    idx = year * 12 + (month - 1) + delta
    return idx // 12, idx % 12 + 1
