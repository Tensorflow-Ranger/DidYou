"""
Shared /calendar handling for chat plugins (Telegram, WhatsApp).

  calendar                 -> status + how to link
  calendar <secret iCal>   -> link a Google Calendar
  calendar off             -> unlink
"""
import logging
from datetime import datetime, timedelta

from config import load_config
from db import get_user, set_user_ical_url
from gcal import TZ, fetch_calendar, normalize_ical_url, upcoming_dy_events

logger = logging.getLogger(__name__)

_poll_minutes = load_config().CALENDAR_POLL_MINUTES

HOW_TO = (
    "To link your Google Calendar:\n"
    "1. Open calendar.google.com on a computer\n"
    "2. Settings > click your calendar > Integrate calendar\n"
    "3. Copy the *Secret address in iCal format*\n"
    "4. Send: calendar <that link>\n\n"
    "Then add *(DY)* to the end of any event title, e.g. _Gym (DY)_, and I'll remind you when it starts "
    "(all-day events at 9 AM)."
)


def calendar_command(user_id: str, arg: str) -> str:
    """Handle the calendar command; `arg` is the original-case text after the command word."""
    arg = arg.strip()
    lowered = arg.lower()

    if lowered in ("off", "stop", "remove", "unlink", "disconnect"):
        set_user_ical_url(user_id, None)
        return "Calendar unlinked. Reminders already created from it are kept (use clear N to remove them)."

    if not arg:
        user = get_user(user_id)
        if user is not None and user["ical_url"]:
            return (
                "Your Google Calendar is linked. Events ending in *(DY)* become reminders "
                f"(checked every {_poll_minutes} min).\n\nSend _calendar off_ to unlink."
            )
        return HOW_TO

    url = normalize_ical_url(arg)
    if url is None:
        return "That doesn't look like a Google Calendar iCal link (it should end in .ics).\n\n" + HOW_TO

    try:
        cal = fetch_calendar(url)
    except Exception as e:
        logger.warning(f"Calendar link check failed for user {user_id}: {type(e).__name__}")
        return (
            "I couldn't read that calendar link. Make sure you copied the *Secret address in iCal format* "
            "(the public address only works if the calendar is public)."
        )

    set_user_ical_url(user_id, url)
    now = datetime.now(TZ)
    upcoming = upcoming_dy_events(cal, now, now + timedelta(days=7))
    lines = [
        "Calendar linked! 📅 Add *(DY)* to the end of an event title and I'll remind you when it starts "
        "(all-day events at 9 AM).",
        "Keep that link private: anyone who has it can read your calendar.",
    ]
    if upcoming:
        lines.append(f"\n(DY) events in the next 7 days: {len(upcoming)}")
        for ev in upcoming[:5]:
            lines.append(f"- {ev['title']} ({ev['time'].strftime('%b %d %I:%M %p')})")
    else:
        lines.append("\nNo (DY) events in the next 7 days yet.")
    return "\n".join(lines)
