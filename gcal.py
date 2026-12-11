"""
Google Calendar integration via each user's secret iCal link.

Events whose title ends in "(DY)" become one-time DidYou tasks that fire at the event's start time
(all-day events at 9:00 AM, without the all-day escalation). The feed is polled by the scheduler;
events that are moved, renamed or deleted before they start have their pending task removed.
"""
import logging
import re
from datetime import date, datetime, timedelta
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo

import requests

from config import Config, load_config
from db import (
    add_task,
    delete_task,
    forget_calendar_event,
    get_calendar_events,
    get_calendar_users,
    get_task,
    prune_calendar_events,
    record_calendar_event,
)

logger = logging.getLogger(__name__)

_config = load_config()
TZ = ZoneInfo(_config.DEFAULT_TIMEZONE)

DY_SUFFIX = re.compile(r"\s*\(\s*DY\s*\)\s*$", re.IGNORECASE)
ALLDAY_EVENT_HOUR = 9           # all-day (DY) events are reminded at 9:00 AM
LOOKAHEAD = timedelta(hours=36)  # how far ahead events are turned into tasks
GRACE = timedelta(minutes=2)     # an event that started this recently is still picked up
MAX_FEED_BYTES = 10 * 1024 * 1024
ALLOWED_HOST = "calendar.google.com"


def normalize_ical_url(raw: str) -> Optional[str]:
    """Return an https Google Calendar iCal URL, or None if it isn't one (only Google is fetched)."""
    url = raw.strip().strip("<>")
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    m = re.match(r"^https://([^/?#]+)/calendar/ical/\S+\.ics$", url, re.IGNORECASE)
    if not m or m.group(1).lower() != ALLOWED_HOST:
        return None
    return url


def fetch_calendar(url: str):
    """Download and parse an iCal feed. Raises on network/parse errors. Never logs the URL (it's a secret)."""
    import icalendar

    resp = requests.get(url, timeout=20, stream=True)
    resp.raise_for_status()
    body = resp.raw.read(MAX_FEED_BYTES + 1, decode_content=True)
    if len(body) > MAX_FEED_BYTES:
        raise ValueError("calendar feed too large")
    return icalendar.Calendar.from_ical(body)


def dy_title(summary) -> Optional[str]:
    """The task text for a (DY) event title, or None if the title doesn't end in (DY)."""
    title = str(summary or "").strip()
    if not DY_SUFFIX.search(title):
        return None
    return DY_SUFFIX.sub("", title).strip() or None


def _remind_time(dtstart) -> Tuple[datetime, bool]:
    """When to remind for an event start value, and whether it's an all-day event."""
    if isinstance(dtstart, datetime):
        if dtstart.tzinfo is None:  # floating time: treat as local
            return dtstart.replace(tzinfo=TZ), False
        return dtstart.astimezone(TZ), False
    if isinstance(dtstart, date):
        return datetime(dtstart.year, dtstart.month, dtstart.day, ALLDAY_EVENT_HOUR, 0, tzinfo=TZ), True
    raise ValueError("unsupported DTSTART")


def upcoming_dy_events(cal, now: datetime, until: datetime) -> List[dict]:
    """(DY) event occurrences whose reminder falls between now-GRACE and until."""
    import recurring_ical_events

    # Start a day early so today's all-day events (which begin at midnight) are included
    occurrences = recurring_ical_events.of(cal).between(now - timedelta(days=1), until)
    found = []
    for ev in occurrences:
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        title = dy_title(ev.get("SUMMARY"))
        if title is None or ev.get("DTSTART") is None:
            continue
        try:
            when, allday = _remind_time(ev.get("DTSTART").dt)
        except ValueError:
            continue
        if when < now - GRACE or when > until:
            continue
        uid = str(ev.get("UID", "")) or title
        found.append({
            "key": f"{uid}|{when.isoformat()}",
            "title": title,
            "time": when,
            "allday": allday,
        })
    found.sort(key=lambda e: e["time"])
    return found


def _notify(registry, user, text: str) -> None:
    from scheduler import messaging_channel  # local import: scheduler imports this module's caller
    try:
        registry.send(messaging_channel(user), user["user_id"], text)
    except Exception as e:
        logger.error(f"Calendar notify failed for user {user['user_id']}: {e}")


def sync_user(user, registry, now: Optional[datetime] = None) -> None:
    """Turn the user's upcoming (DY) events into tasks and drop tasks for events that disappeared."""
    user_id = user["user_id"]
    now = now or datetime.now(TZ)
    until = now + LOOKAHEAD
    try:
        cal = fetch_calendar(user["ical_url"])
    except Exception as e:
        # Keep existing tasks: a failed fetch is not evidence that events were deleted
        logger.warning(f"Calendar fetch failed for user {user_id}: {type(e).__name__}")
        return

    events = upcoming_dy_events(cal, now, until)
    current_keys = {e["key"] for e in events}
    imported = {row["event_key"]: row for row in get_calendar_events(user_id)}

    # Events that were moved, renamed (lost "(DY)") or deleted before starting.
    # Removal notices are held back so a moved event gets one "moved" message instead of two.
    removed = {}  # event UID -> task text
    for key, row in imported.items():
        if key in current_keys:
            continue
        start = datetime.fromisoformat(row["start_time"])
        if start <= now:
            continue  # already happened; leave its task alone
        task = get_task(row["task_id"]) if row["task_id"] else None
        if task is not None and task["user_id"] == user_id and task["status"] == "pending":
            delete_task(task["id"])
            removed[key.rsplit("|", 1)[0]] = task["message"]
        forget_calendar_event(user_id, key)

    for ev in events:
        if ev["key"] in imported:
            continue
        task_id = add_task(message=ev["title"], user_id=user_id, time=ev["time"].isoformat())
        if task_id is None:
            # A pending task with the same text exists (e.g. yesterday's occurrence); try again next poll
            continue
        record_calendar_event(user_id, ev["key"], task_id, ev["time"].isoformat())
        task = get_task(task_id)
        when = ev["time"].strftime("%b %d at %I:%M %p")
        num = task["num"] if task else "?"
        uid = ev["key"].rsplit("|", 1)[0]
        if uid in removed:
            removed.pop(uid)
            _notify(registry, user, f"📅 '{ev['title']}' moved in your calendar: I'll now remind you on {when} (task {num}).")
        else:
            _notify(registry, user, f"📅 From your calendar: I'll remind you to '{ev['title']}' on {when} (task {num}).")
        logger.info(f"Calendar: user {user_id} event imported as task {task_id}")

    for text in removed.values():
        _notify(registry, user, f"📅 '{text}' is no longer in your calendar, so I removed its reminder.")


def sync_calendars(registry, config: Config) -> None:
    """Scheduler job: sync every user who linked a calendar."""
    now = datetime.now(TZ)
    for user in get_calendar_users():
        try:
            sync_user(user, registry, now)
        except Exception as e:
            logger.error(f"Calendar sync error for user {user['user_id']}: {e}", exc_info=True)
    prune_calendar_events((now - timedelta(days=2)).isoformat())
