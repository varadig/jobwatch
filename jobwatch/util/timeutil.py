"""Time helpers: ISO strings, parsing and formatting dates, the local time zone."""
import os
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from jobwatch.i18n import _


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def epoch_iso(v):
    try:
        return datetime.fromtimestamp(int(float(v)), timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def rfc822_iso(v):
    try:
        return parsedate_to_datetime(v).isoformat()
    except Exception:
        return ""


def parsedate_iso(value):
    try:
        return parsedate_to_datetime(str(value)).isoformat()
    except Exception:
        return ""


def local_tz():
    return datetime.now().astimezone().tzinfo


def local_tz_name():
    return os.environ.get("TZ") or time.tzname[0] or "local time"


def to_local(dt):
    return dt.astimezone(local_tz()) if dt.tzinfo else dt.replace(tzinfo=local_tz())


def parse_local(date_s, time_s):
    """The form's date + time (the server's local time) as an aware datetime, or None."""
    try:
        return datetime.strptime("%s %s" % (date_s.strip(), (time_s or "09:00").strip()), "%Y-%m-%d %H:%M").astimezone()
    except ValueError:
        return None


def fmt_dt(s):
    if not s:
        return ""
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo:
            d = d.astimezone()
        return d.strftime("%Y-%m-%d %H:%M") if (d.hour or d.minute) else d.strftime("%Y-%m-%d")
    except Exception:
        return s[:16]


def parse_dt(s):
    """Date in mixed formats -> timezone-aware datetime (UTC if none given), or None."""
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            d = parsedate_to_datetime(s)
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def days_ago(d):
    """How many calendar days ago (local time)."""
    return (datetime.now().astimezone().date() - d.astimezone().date()).days


def rel_day(n):
    if n <= 0:
        return _("ma")
    if n == 1:
        return _("tegnap")
    if n < 14:
        return _("%d napja") % n
    if n < 60:
        return _("%d hete") % (n // 7)
    return _("%d hónapja") % (n // 30)


BUCKETS = [(0, "Ma"), (1, "Tegnap"), (6, "Ezen a héten (2–6 napja)"), (13, "Múlt héten (7–13 napja)"),
           (30, "2–4 hete"), (10 ** 6, "30 napnál régebbi – valószínűleg elavult")]


def bucket_of(n):
    for lim, name in BUCKETS:
        if n <= lim:
            return _(name)
    return _(BUCKETS[-1][1])
