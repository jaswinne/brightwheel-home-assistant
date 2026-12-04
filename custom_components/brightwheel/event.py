"""Event platform for Brightwheel.

Added 2026 by sNNNeaker.
"""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BrightwheelConfigEntry, BrightwheelCoordinator
from .data import (
    EVENT_TYPES,
    activity_details,
    activity_time,
    actor_name,
    event_type,
    friendly_type,
    image_url,
)
from .entity import BrightwheelEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BrightwheelConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up event entities."""
    coordinator = entry.runtime_data
    entities: list[EventEntity] = [
        BrightwheelActivityEvent(coordinator, student_id)
        for student_id in coordinator.data
    ]
    entities.append(BrightwheelSignupsEvent(coordinator, entry.entry_id))
    async_add_entities(entities)


class BrightwheelActivityEvent(BrightwheelEntity, EventEntity):
    """Fires for every new activity."""

    _attr_event_types = EVENT_TYPES

    def __init__(self, coordinator: BrightwheelCoordinator, student_id: str) -> None:
        """Initialize and seed the seen set with existing history."""
        super().__init__(coordinator, student_id, "activity")
        student = self.student
        self._seen: set[str] = {
            str(a["object_id"])
            for a in (student.activities if student else [])
            if a.get("object_id")
        }
        self._seen_messages: set[str] = (
            {student.latest_message["message_id"]}
            if (student and student.latest_message and student.latest_message.get("message_id"))
            else set()
        )
        self._seen_forms: set[str] = {
            str(f.get("id") or f.get("form_id"))
            for f in (student.forms if student else [])
            if (f.get("id") or f.get("form_id"))
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        """Trigger events for unseen activities, oldest first."""
        student = self.student
        if student is not None:
            new = [
                a
                for a in student.activities
                if a.get("object_id") and str(a["object_id"]) not in self._seen
            ]
            for activity in reversed(new):  # activities are newest first
                self._seen.add(str(activity["object_id"]))
                when = activity_time(activity)
                self._trigger_event(
                    event_type(activity),
                    {
                        "activity_id": str(activity["object_id"]),
                        "action_type": activity.get("action_type"),
                        "friendly_type": friendly_type(activity),
                        "student_name": student.name,
                        "time": when.isoformat() if when else None,
                        "details": activity_details(activity),
                        "note": activity.get("note"),
                        "by": actor_name(activity),
                        "photo_url": image_url(activity),
                    },
                )
            msg = student.latest_message
            if msg and msg.get("message_id") and msg["message_id"] not in self._seen_messages:
                self._seen_messages.add(msg["message_id"])
                self._trigger_event(
                    "message",
                    {
                        "student_name": student.name,
                        **msg,
                    },
                )
            for form in student.forms:
                fid = str(form.get("id") or form.get("form_id") or "")
                if fid and fid not in self._seen_forms:
                    self._seen_forms.add(fid)
                    self._trigger_event(
                        "form",
                        {
                            "student_name": student.name,
                            "form_id": fid,
                            "form_name": form.get("form_name"),
                            "form_type": form.get("form_type"),
                            "state": form.get("state"),
                            "is_due": form.get("is_due"),
                            "due_date": form.get("due_date"),
                        },
                    )
        self.async_write_ha_state()


class BrightwheelSignupsEvent(CoordinatorEntity[BrightwheelCoordinator], EventEntity):
    """Fires whenever the school publishes a new sign-up sheet."""

    _attr_has_entity_name = True
    _attr_translation_key = "signups"
    _attr_event_types = ["new_signup"]

    def __init__(self, coordinator: BrightwheelCoordinator, entry_id: str) -> None:
        """Initialize and seed seen sheet IDs."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_signups_event"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_account")},
            name="Brightwheel Account",
            manufacturer="Brightwheel",
        )
        self._seen_sheets: set[str] = {
            str(s["id"]) for s in coordinator.signup_sheets if s.get("id")
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        """Trigger event for unseen sign-up sheets."""
        for sheet in self.coordinator.signup_sheets:
            sid = str(sheet.get("id") or "")
            if sid and sid not in self._seen_sheets:
                self._seen_sheets.add(sid)
                creator = (
                    sheet.get("created_by")
                    if isinstance(sheet.get("created_by"), dict)
                    else {}
                )
                by = (
                    f"{creator.get('first_name') or ''} {creator.get('last_name') or ''}".strip()
                    or None
                )
                self._trigger_event(
                    "new_signup",
                    {
                        "sheet_id": sid,
                        "name": (sheet.get("name") or "Sign-up").strip(),
                        "description": (sheet.get("description") or "").strip(),
                        "slot_dates": sheet.get("slot_dates") or [],
                        "available_spots": sheet.get("available_spot_count"),
                        "signed_up": bool(sheet.get("signed_up")),
                        "by": by,
                    },
                )
        self.async_write_ha_state()
