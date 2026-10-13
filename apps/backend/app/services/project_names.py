"""
The name shown for a customer project, to customers and staff alike.

Projects are created as "Project <n>" (n = how many the customer had then),
and the frontend showed those as positions, so names renumbered: after one
was ordered, "Project 2" became "Project 1". Staff saw dozens of different
customers' projects all called "Project 1".

Rule (mirrored in apps/frontend/src/lib/projectName.ts -- keep both in step):
- a name the customer typed is shown as-is;
- an auto name ("Project", "Project 7", empty) is shown from the content:
  "<first part> + <n> parts · <day Mon>", e.g. "Bracket + 3 parts · 13 Oct".
  First part = alphabetically first file name, without its extension; the
  date is the project's creation day in India time. It never renumbers.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

_AUTO_NAME = re.compile(r"^\s*project\s*\d*\s*$", re.IGNORECASE)
_STORAGE_HASH = re.compile(r"^[0-9a-f]{64}$", re.IGNORECASE)
_IST = timezone(timedelta(hours=5, minutes=30))
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def is_auto_name(name: Optional[str]) -> bool:
    return not (name or "").strip() or bool(_AUTO_NAME.match(name or ""))


def part_label(file_name: Optional[str]) -> str:
    """A file name without its extension; a storage hash (old records) reads as 'Part'."""
    base = (file_name or "").replace("\\", "/").split("/")[-1].strip()
    stem = base.rsplit(".", 1)[0] if "." in base else base
    return "Part" if not stem or _STORAGE_HASH.match(stem) else stem


def _day(created_at: Any) -> Optional[str]:
    if isinstance(created_at, str):
        try:
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(created_at, datetime):
        return None
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    d = created_at.astimezone(_IST)
    return f"{d.day} {_MONTHS[d.month - 1]}"


def project_display_name(name: Optional[str], file_names: Iterable[Optional[str]], created_at: Any) -> str:
    if not is_auto_name(name):
        return (name or "").strip()
    names = [n for n in (file_names or []) if n]
    if names:
        first = sorted((part_label(n) for n in names), key=str.lower)[0]
        others = len(names) - 1
        label = f"{first} + {others} part{'' if others == 1 else 's'}" if others else first
    else:
        label = "Untitled project"
    day = _day(created_at)
    return f"{label} · {day}" if day else label


def _get(obj: Any, key: str) -> Any:
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def display_name_of(project: Any) -> str:
    """project_display_name for a Project row or dict (items included or not)."""
    items = _get(project, "items") or []
    return project_display_name(
        _get(project, "name"),
        [_get(i, "fileName") for i in items],
        _get(project, "createdAt"),
    )


def with_display_name(project: Any) -> dict:
    """A Project row as a dict with `displayName` added (`name` is left as
    stored, so a generated name is never saved back as if the customer typed it)."""
    if hasattr(project, "model_dump"):
        data = project.model_dump()
    elif isinstance(project, dict):
        data = dict(project)
    else:
        data = dict(vars(project))
    data["displayName"] = display_name_of(project)
    return data
