"""Data model and pure helpers for Brightwheel activities.

Added 2026 by sNNNeaker.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util

from .const import MAX_TODAY_ACTIVITIES

CHECKIN = "ac_checkin"

EVENT_TYPES = [
    "check_in",
    "check_out",
    "potty",
    "food",
    "nap",
    "photo",
    "video",
    "note",
    "incident",
    "message",
    "form",
    "other",
]


@dataclass
class StudentData:
    """Activities, latest message, and forms of one student."""

    student_id: str
    name: str
    activities: list[dict[str, Any]] = field(default_factory=list)
    school_id: str | None = None
    school_name: str | None = None
    enrollment_status: str | None = None
    profile_photo_url: str | None = None
    latest_message: dict[str, Any] | None = None
    forms: list[dict[str, Any]] = field(default_factory=list)


def school_label(
    school_id: str | None, school_name: str | None, status: str | None
) -> str | None:
    """School name for the device, with the enrollment status if not active."""
    label = school_name or (f"School {school_id[:8]}" if school_id else None)
    if label and status and status.lower() != "active":
        label = f"{label} ({status})"
    return label


def profile_photo_url(student: dict[str, Any]) -> str | None:
    """URL of the student's profile photo (string, or a dict of sizes)."""
    value = student.get("profile_photo")
    if isinstance(value, str):
        return value if value.startswith("http") else None
    if isinstance(value, dict):
        for key in ("url", "original", "large", "medium", "thumb"):
            url = value.get(key)
            if isinstance(url, str) and url.startswith("http"):
                return url
        for url in value.values():
            if isinstance(url, str) and url.startswith("http"):
                return url
    return None


def activity_time(activity: dict[str, Any]) -> datetime | None:
    """Return the local event time of an activity."""
    for key in ("event_date", "created_at"):
        value = activity.get(key)
        if isinstance(value, str) and (parsed := dt_util.parse_datetime(value)):
            return dt_util.as_local(parsed)
    return None


def sort_activities(activities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return activities newest first."""
    floor = dt_util.utc_from_timestamp(0)
    return sorted(
        activities,
        key=lambda a: activity_time(a) or floor,
        reverse=True,
    )


def actor_name(activity: dict[str, Any]) -> str | None:
    """Return the full name of the activity's actor."""
    actor = activity.get("actor")
    if not isinstance(actor, dict):
        return None
    name = f"{actor.get('first_name') or ''} {actor.get('last_name') or ''}".strip()
    return name or None


def checkin_state(activity: dict[str, Any]) -> bool | None:
    """Return True if checked in, False if checked out, None if unknown."""
    state = activity.get("state")
    if state is not None and str(state) in ("1", "2"):
        return str(state) == "1"
    if isinstance(activity.get("checked_in"), bool):
        return activity["checked_in"]
    blob = activity.get("details_blob")
    if isinstance(blob, dict):
        if isinstance(blob.get("checked_in"), bool):
            return blob["checked_in"]
        if blob.get("state") is not None and str(blob["state"]) in ("1", "2"):
            return str(blob["state"]) == "1"
    return None


def checkin_events(activities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return check-in/out activities, order preserved."""
    return [a for a in activities if a.get("action_type") == CHECKIN]


def last_check(
    activities: list[dict[str, Any]], state: bool
) -> tuple[datetime | None, str | None]:
    """Return (time, actor) of the newest check-in (True) or check-out (False)."""
    for activity in checkin_events(activities):
        if checkin_state(activity) is state:
            return activity_time(activity), actor_name(activity)
    return None, None


def is_checked_in_today(activities: list[dict[str, Any]], now: datetime) -> bool | None:
    """Return True if the newest check event of today is a check-in."""
    today = dt_util.as_local(now).date()
    for activity in checkin_events(activities):
        when = activity_time(activity)
        if when is not None and when.date() == today:
            return checkin_state(activity)
    return False


def friendly_type(activity: dict[str, Any]) -> str:
    """Return a readable activity type."""
    action = str(activity.get("action_type") or "")
    if action == CHECKIN:
        return "Check-out" if checkin_state(activity) is False else "Check-in"
    names = {
        "ac_photo": "Photo",
        "ac_video": "Video",
        "ac_note": "Note",
        "ac_kudo": "Kudos",
    }
    if action in names:
        return names[action]
    cleaned = action.removeprefix("ac_").replace("_", " ").strip()
    return cleaned.title() if cleaned else "Activity"


def event_type(activity: dict[str, Any]) -> str:
    """Return the event entity type of an activity."""
    action = activity.get("action_type")
    if action == CHECKIN:
        state = checkin_state(activity)
        if state is None:
            return "other"
        return "check_in" if state else "check_out"
    return {
        "ac_potty": "potty",
        "ac_food": "food",
        "ac_nap": "nap",
        "ac_photo": "photo",
        "ac_video": "video",
        "ac_note": "note",
        "ac_incident": "incident",
    }.get(str(action), "other")


def activity_details(activity: dict[str, Any]) -> str | None:
    """Format human-readable details from Brightwheel's details_blob."""
    blob = activity.get("details_blob")
    if not isinstance(blob, dict) or not blob:
        return None
    skip_keys = {"state", "checked_in", "id", "object_id", "version"}
    parts: list[str] = []
    for k, v in blob.items():
        if k in skip_keys or v is None or v == "" or v is False:
            continue
        if isinstance(v, bool):
            parts.append(k.replace("_", " ").title())
        elif isinstance(v, list):
            items = [str(x).replace("_", " ").strip() for x in v if x]
            if items:
                parts.append(", ".join(items))
        elif isinstance(v, (str, int, float)):
            val = str(v).replace("_", " ").strip()
            if val:
                parts.append(val)
    return " · ".join(parts) if parts else None


def potty_events(activities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return potty activities, newest first."""
    return [a for a in activities if a.get("action_type") == "ac_potty"]


def last_potty(activities: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the newest potty activity dict, if any."""
    events = potty_events(activities)
    return events[0] if events else None


def today_potty_events(
    activities: list[dict[str, Any]], now: datetime
) -> list[dict[str, Any]]:
    """Return today's potty activities, newest first."""
    today = dt_util.as_local(now).date()
    out: list[dict[str, Any]] = []
    for a in potty_events(activities):
        when = activity_time(a)
        if when is not None and when.date() == today:
            out.append(
                {
                    "time": when.isoformat(),
                    "details": activity_details(a),
                    "note": a.get("note"),
                    "by": actor_name(a),
                }
            )
    return out


def image_url(activity: dict[str, Any]) -> str | None:
    """Return the full-size image url of an activity, if any."""
    media = activity.get("media")
    if isinstance(media, dict):
        return media.get("image_url") or None
    return None


def today_activities(
    activities: list[dict[str, Any]], now: datetime
) -> list[dict[str, Any]]:
    """Return today's activities (max 30), newest first."""
    today = dt_util.as_local(now).date()
    result: list[dict[str, Any]] = []
    for activity in activities:
        when = activity_time(activity)
        if when is None or when.date() != today:
            continue
        result.append(
            {
                "time": when.isoformat(),
                "type": friendly_type(activity),
                "details": activity_details(activity),
                "note": activity.get("note"),
                "by": actor_name(activity),
            }
        )
        if len(result) >= MAX_TODAY_ACTIVITIES:
            break
    return result


def message_sender_name(message: dict[str, Any]) -> str | None:
    """Return sender name from a v2 message dict."""
    sender = message.get("sender")
    if not isinstance(sender, dict):
        return None
    name = f"{sender.get('first_name') or ''} {sender.get('last_name') or ''}".strip()
    return name or None


def parse_thread_message(thread: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a v2 message_threads item into a compact dict."""
    msg = thread.get("message")
    if not isinstance(msg, dict):
        return None
    msg_id = msg.get("object_id") or thread.get("object_id")
    if not msg_id:
        return None
    created = msg.get("created_at")
    when = dt_util.as_local(parsed) if (isinstance(created, str) and (parsed := dt_util.parse_datetime(created))) else None
    body = (msg.get("body") or "").strip()
    attachments = msg.get("attachments") or []
    return {
        "message_id": str(msg_id),
        "thread_id": thread.get("thread_id"),
        "body": body,
        "by": message_sender_name(msg),
        "time": when.isoformat() if when else created,
        "read": msg.get("read"),
        "broadcast": msg.get("broadcast"),
        "attachments": attachments if isinstance(attachments, list) else [],
    }


def summarize_forms(forms: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (due_forms, all_forms) normalized summaries."""
    all_forms: list[dict[str, Any]] = []
    due_forms: list[dict[str, Any]] = []
    done_states = {"accepted", "submitted", "completed", "approved"}
    for f in forms:
        fid = f.get("id") or f.get("form_id")
        if not fid:
            continue
        state = str(f.get("state") or "").lower()
        is_due = bool(f.get("is_due")) or (state not in done_states and not f.get("is_expired"))
        item = {
            "id": str(fid),
            "form_id": f.get("form_id"),
            "form_name": f.get("form_name") or "Form",
            "form_type": f.get("form_type"),
            "state": f.get("state"),
            "is_due": is_due,
            "due_date": f.get("due_date"),
            "created_at": f.get("created_at"),
        }
        all_forms.append(item)
        if is_due:
            due_forms.append(item)
    return due_forms, all_forms


def summarize_signups(
    sheets: list[dict[str, Any]], today_iso: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (open_upcoming, all_upcoming) normalized sign-up sheet summaries."""
    open_upcoming: list[dict[str, Any]] = []
    all_upcoming: list[dict[str, Any]] = []
    for s in sheets:
        sid = s.get("id")
        if not sid:
            continue
        slot_dates = [str(d) for d in (s.get("slot_dates") or []) if d]
        # Treat sheets with no slot_dates or with any date >= today as upcoming.
        is_upcoming = (not slot_dates) or any(d >= today_iso for d in slot_dates)
        if not is_upcoming:
            continue
        creator = s.get("created_by") if isinstance(s.get("created_by"), dict) else {}
        by = f"{creator.get('first_name') or ''} {creator.get('last_name') or ''}".strip() or None
        school = s.get("school") if isinstance(s.get("school"), dict) else {}
        avail = int(s.get("available_spot_count") or 0)
        item = {
            "id": str(sid),
            "name": (s.get("name") or "Sign-up").strip(),
            "description": (s.get("description") or "").strip(),
            "slot_dates": slot_dates,
            "available_spots": avail,
            "signed_up": bool(s.get("signed_up")),
            "school": school.get("name"),
            "by": by,
            "created_at": s.get("created_at"),
        }
        all_upcoming.append(item)
        if avail > 0 and not item["signed_up"]:
            open_upcoming.append(item)
    return open_upcoming, all_upcoming


def latest_photo(
    activities: list[dict[str, Any]],
) -> tuple[str | None, datetime | None]:
    """Return (url, time) of the newest photo."""
    for activity in activities:
        if activity.get("action_type") == "ac_photo" and (url := image_url(activity)):
            return url, activity_time(activity)
    return None, None
