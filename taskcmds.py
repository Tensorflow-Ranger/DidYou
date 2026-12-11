"""
Shared /done and /clear handling for chat plugins (Telegram, WhatsApp).
Users refer to tasks by their per-user number (1, 2, 3...), not the internal db id.
"""
import re
from typing import List

from db import clear_task, complete_task, get_task_by_num

# One or more task numbers separated by spaces, commas, "&" or "and": "1", "1 2 3", "1,2", "1 and 2"
IDS_PATTERN = r"(\d+(?:(?:\s*,\s*|\s+and\s+|\s*&\s*|\s+)\d+)*)"


def parse_nums(text: str) -> List[int]:
    """Extract task numbers from text, de-duplicated, in the order given."""
    seen = []
    for n in re.findall(r"\d+", text):
        n = int(n)
        if n not in seen:
            seen.append(n)
    return seen


def _join(nums: List[int]) -> str:
    return ", ".join(str(n) for n in nums)


def _missing_line(missing: List[int]) -> str:
    label = "Task" if len(missing) == 1 else "Tasks"
    return f"{label} {_join(missing)} not found."


def clear_command(user_id: str, nums: List[int]) -> str:
    """Clear each numbered task; returns the reply text."""
    cleared = [n for n in nums if clear_task(n, user_id)]
    missing = [n for n in nums if n not in cleared]
    lines = []
    if cleared:
        lines.append(f"{'Task' if len(cleared) == 1 else 'Tasks'} {_join(cleared)} cleared.")
    if missing:
        lines.append(_missing_line(missing))
    return "\n".join(lines)


def done_command(user_id: str, nums: List[int]) -> str:
    """Mark each numbered task done; returns the reply text."""
    lines = []
    missing = []
    plain_done = []
    for n in nums:
        task = get_task_by_num(user_id, n)
        if task is None:
            missing.append(n)
            continue
        is_recurring, next_time, streak = complete_task(task["id"])
        if is_recurring:
            lines.append(f"Task {n} completed! Streak: {streak}\nNext: {next_time}")
        else:
            plain_done.append(n)
    if plain_done:
        lines.insert(0, f"{'Task' if len(plain_done) == 1 else 'Tasks'} {_join(plain_done)} marked done!")
    if missing:
        lines.append(_missing_line(missing))
    return "\n".join(lines)
