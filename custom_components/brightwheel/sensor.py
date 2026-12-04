"""Sensor platform for Brightwheel.

Added 2026 by sNNNeaker.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import BrightwheelConfigEntry, BrightwheelCoordinator
from .data import (
    activity_details,
    activity_time,
    actor_name,
    friendly_type,
    last_check,
    last_potty,
    summarize_forms,
    summarize_signups,
    today_activities,
    today_potty_events,
)
from .entity import BrightwheelEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BrightwheelConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensors."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    for student_id in coordinator.data:
        entities.append(BrightwheelLastCheckSensor(coordinator, student_id, True))
        entities.append(BrightwheelLastCheckSensor(coordinator, student_id, False))
        entities.append(BrightwheelLastPottySensor(coordinator, student_id))
        entities.append(BrightwheelLatestActivitySensor(coordinator, student_id))
        entities.append(BrightwheelLatestMessageSensor(coordinator, student_id))
        entities.append(BrightwheelFormsDueSensor(coordinator, student_id))
    entities.append(BrightwheelOpenSignupsSensor(coordinator, entry.entry_id))
    async_add_entities(entities)


class BrightwheelLastCheckSensor(BrightwheelEntity, SensorEntity):
    """Time of the last check-in or check-out."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self, coordinator: BrightwheelCoordinator, student_id: str, check_in: bool
    ) -> None:
        """Initialize."""
        super().__init__(
            coordinator, student_id, "last_check_in" if check_in else "last_check_out"
        )
        self._check_in = check_in

    @property
    def native_value(self) -> datetime | None:
        """Return the time."""
        student = self.student
        return last_check(student.activities, self._check_in)[0] if student else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return who did it."""
        student = self.student
        by = last_check(student.activities, self._check_in)[1] if student else None
        return {"by": by}


class BrightwheelLatestActivitySensor(BrightwheelEntity, SensorEntity):
    """The most recent activity."""

    def __init__(self, coordinator: BrightwheelCoordinator, student_id: str) -> None:
        """Initialize."""
        super().__init__(coordinator, student_id, "latest_activity")

    @property
    def native_value(self) -> str | None:
        """Return the friendly type of the newest activity."""
        student = self.student
        if not student or not student.activities:
            return None
        return friendly_type(student.activities[0])[:255]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details and today's list."""
        student = self.student
        if not student:
            return {}
        today = today_activities(student.activities, dt_util.now())
        if not student.activities:
            return {"today": today}
        newest = student.activities[0]
        when = activity_time(newest)
        return {
            "time": when.isoformat() if when else None,
            "details": activity_details(newest),
            "note": newest.get("note"),
            "by": actor_name(newest),
            "today": today,
        }


class BrightwheelLastPottySensor(BrightwheelEntity, SensorEntity):
    """Time and details of the last potty activity."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:toilet"

    def __init__(self, coordinator: BrightwheelCoordinator, student_id: str) -> None:
        """Initialize."""
        super().__init__(coordinator, student_id, "last_potty")

    @property
    def native_value(self) -> datetime | None:
        """Return the timestamp of the newest potty event."""
        student = self.student
        if not student:
            return None
        newest = last_potty(student.activities)
        return activity_time(newest) if newest else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return potty details, note, staff member, and today's count/log."""
        student = self.student
        if not student:
            return {}
        today = today_potty_events(student.activities, dt_util.now())
        newest = last_potty(student.activities)
        return {
            "details": activity_details(newest) if newest else None,
            "note": newest.get("note") if newest else None,
            "by": actor_name(newest) if newest else None,
            "today_count": len(today),
            "today": today,
        }


class BrightwheelLatestMessageSensor(BrightwheelEntity, SensorEntity):
    """Most recent Brightwheel chat message for this student."""

    _attr_icon = "mdi:message-text"

    def __init__(self, coordinator: BrightwheelCoordinator, student_id: str) -> None:
        """Initialize."""
        super().__init__(coordinator, student_id, "latest_message")

    @property
    def native_value(self) -> str | None:
        """Return a short preview of the newest message."""
        student = self.student
        if not student or not student.latest_message:
            return None
        body = student.latest_message.get("body") or ""
        if body:
            return body[:250]
        atts = student.latest_message.get("attachments") or []
        return f"({len(atts)} attachment(s))" if atts else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return full message metadata and attachments."""
        student = self.student
        if not student or not student.latest_message:
            return {}
        return dict(student.latest_message)


class BrightwheelFormsDueSensor(BrightwheelEntity, SensorEntity):
    """Number of pending/due school forms for this student."""

    _attr_icon = "mdi:file-document-alert"

    def __init__(self, coordinator: BrightwheelCoordinator, student_id: str) -> None:
        """Initialize."""
        super().__init__(coordinator, student_id, "forms_due")

    @property
    def native_value(self) -> int:
        """Return count of due/pending forms."""
        student = self.student
        if not student:
            return 0
        due, _ = summarize_forms(student.forms)
        return len(due)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return due and all form summaries."""
        student = self.student
        if not student:
            return {}
        due, all_forms = summarize_forms(student.forms)
        return {
            "total_forms": len(all_forms),
            "due_forms": due,
            "all_forms": all_forms,
        }


class BrightwheelOpenSignupsSensor(
    CoordinatorEntity[BrightwheelCoordinator], SensorEntity
):
    """Number of upcoming Brightwheel sign-up sheets you haven't signed up for yet."""

    _attr_has_entity_name = True
    _attr_translation_key = "open_signups"
    _attr_icon = "mdi:clipboard-text-clock"

    def __init__(self, coordinator: BrightwheelCoordinator, entry_id: str) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_open_signups"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_account")},
            name="Brightwheel Account",
            manufacturer="Brightwheel",
        )

    @property
    def native_value(self) -> int:
        """Return count of upcoming open sign-up sheets not yet signed up for."""
        today_iso = dt_util.now().date().isoformat()
        open_upcoming, _ = summarize_signups(self.coordinator.signup_sheets, today_iso)
        return len(open_upcoming)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return upcoming open and all upcoming sign-up sheets."""
        today_iso = dt_util.now().date().isoformat()
        open_upcoming, all_upcoming = summarize_signups(
            self.coordinator.signup_sheets, today_iso
        )
        return {
            "open_upcoming": open_upcoming,
            "all_upcoming": all_upcoming,
            "total_sheets": len(self.coordinator.signup_sheets),
        }
