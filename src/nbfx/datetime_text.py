"""The characters a DateTimeText record stands for, and the record a text maps to."""
import re
from datetime import datetime, timedelta
from typing import Optional, Pattern, Tuple

TICKS_PER_SECOND: int = 10_000_000
DOTNET_EPOCH: datetime = datetime(1, 1, 1)
TZ_UNSPECIFIED: int = 0
TZ_UTC: int = 1
TZ_LOCAL: int = 2

# A date, optionally a time with up to seven fraction digits, optionally "Z".
# An explicit offset has no record: TZ 2 stands for the decoder's own offset.
DATETIME_PATTERN: Pattern[str] = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,7}))?)?(Z?)")


# Renders ticks and TZ as [MC-NBFX] 2.2.3.12 says: a bare date at midnight,
# no fraction when it is zero, never a trailing zero, then the zone suffix.
def datetime_text(ticks: int, tz: int) -> str:
    seconds, fraction = divmod(ticks, TICKS_PER_SECOND)
    moment = DOTNET_EPOCH + timedelta(seconds=seconds)
    text = f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
    if seconds % 86400 or fraction:
        text += _clock(moment, fraction)
    return text + _zone(tz)


# Renders the time of day, with the fraction of a second when there is one.
def _clock(moment: datetime, fraction: int) -> str:
    text = f"T{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}"
    if fraction:
        text += "." + f"{fraction:07d}".rstrip("0")
    return text


# Renders the zone suffix: "Z" for UTC, the decoder's offset for local time.
def _zone(tz: int) -> str:
    if tz == TZ_UTC:
        return "Z"
    if tz != TZ_LOCAL:
        return ""
    offset = datetime.now().astimezone().utcoffset() or timedelta(0)
    minutes = int(offset.total_seconds()) // 60
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


# Reads a text as (ticks, TZ), or None when it is not a date a record can
# carry: an impossible date, an explicit offset, anything else.
def datetime_ticks(text: str) -> Optional[Tuple[int, int]]:
    match = DATETIME_PATTERN.fullmatch(text)
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(part or 0) for part in match.groups()[:6])
    try:
        moment = datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    seconds = (moment - DOTNET_EPOCH) // timedelta(seconds=1)
    fraction = int((match.group(7) or "").ljust(7, "0"))
    zone = TZ_UTC if match.group(8) else TZ_UNSPECIFIED
    return seconds * TICKS_PER_SECOND + fraction, zone
