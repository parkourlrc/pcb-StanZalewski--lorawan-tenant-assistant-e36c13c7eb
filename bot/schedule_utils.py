"""
Shared working-day / open-window logic for the gate scheduler AND the bot.

Reuses the Polish public-holiday calendar that the UniFi door scheduler already
keeps up to date (holidays.json: {"2026":["2026-01-01", ...], ...}). Timezone,
holiday file path and the open/close times are all env-overridable so the same
module works on the host (scheduler) and inside the bot container.
"""
import json
import os
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.getenv("SCHED_TZ", "Europe/Warsaw"))
HOLIDAYS_FILE = os.getenv("HOLIDAYS_FILE", "/opt/unifi-door/holidays.json")
OPEN_HHMM = os.getenv("OPEN_HHMM", "05:45")
CLOSE_HHMM = os.getenv("CLOSE_HHMM", "16:00")


def _hhmm(s):
    h, m = s.split(":")
    return dtime(int(h), int(m))


OPEN_T = _hhmm(OPEN_HHMM)
CLOSE_T = _hhmm(CLOSE_HHMM)


def load_holidays():
    try:
        with open(HOLIDAYS_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def is_working_day(d, holidays=None):
    """d: datetime.date. Weekday and not a Polish public holiday."""
    if d.weekday() >= 5:      # Sat/Sun
        return False
    h = holidays if holidays is not None else load_holidays()
    return d.isoformat() not in h.get(str(d.year), [])


def in_open_window(dt=None, holidays=None):
    """True when the gate should be held open (working day, OPEN_T <= t < CLOSE_T)."""
    dt = dt or datetime.now(TZ)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    if not is_working_day(dt.date(), holidays):
        return False
    t = dt.time()
    return OPEN_T <= t < CLOSE_T


def now_tz():
    return datetime.now(TZ)
