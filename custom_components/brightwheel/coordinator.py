"""DataUpdateCoordinator for Brightwheel.

Modified 2026 by sNNNeaker: email/2FA login, new entities.
Enhanced fork: school-hours-aware dynamic polling interval.
"""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    BrightwheelApi,
    BrightwheelAuthError,
    BrightwheelError,
    BrightwheelForbiddenError,
)
from .const import (
    CONF_ACTIVE_INTERVAL,
    CONF_EXCLUDED_STUDENTS,
    CONF_OFF_HOURS_INTERVAL,
    CONF_SCHOOL_HOURS_ONLY,
    DEFAULT_ACTIVE_INTERVAL,
    DEFAULT_OFF_HOURS_INTERVAL,
    DEFAULT_SCHOOL_HOURS_ONLY,
    DOMAIN,
    HISTORY_DAYS,
    SCHOOL_END_HOUR,
    SCHOOL_START_HOUR,
)
from .data import (
    StudentData,
    parse_thread_message,
    profile_photo_url,
    school_label,
    sort_activities,
)

_LOGGER = logging.getLogger(__name__)

type BrightwheelConfigEntry = ConfigEntry[BrightwheelCoordinator]


def compute_poll_interval(options: dict[str, Any]) -> timedelta:
    """Return active interval during weekday school hours, slower off-hours."""
    school_hours_only = options.get(CONF_SCHOOL_HOURS_ONLY, DEFAULT_SCHOOL_HOURS_ONLY)
    active_min = max(5, int(options.get(CONF_ACTIVE_INTERVAL, DEFAULT_ACTIVE_INTERVAL)))
    off_min = max(
        active_min, int(options.get(CONF_OFF_HOURS_INTERVAL, DEFAULT_OFF_HOURS_INTERVAL))
    )
    if not school_hours_only:
        return timedelta(minutes=active_min)

    now = dt_util.now()
    is_weekday = now.weekday() < 5
    in_school_hours = SCHOOL_START_HOUR <= now.hour < SCHOOL_END_HOUR
    return timedelta(minutes=active_min if (is_weekday and in_school_hours) else off_min)


class BrightwheelCoordinator(DataUpdateCoordinator[dict[str, StudentData]]):
    """Fetch and cache Brightwheel activity data."""

    config_entry: BrightwheelConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: BrightwheelConfigEntry,
        api: BrightwheelApi,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=compute_poll_interval(dict(entry.options)),
        )
        self.api = api
        self._students: list[dict[str, Any]] = []
        self._school_names: dict[str, str | None] = {}
        # Every student on the account (id -> "name – school"), for the options.
        self.all_students: dict[str, str] = {}
        self.signup_sheets: list[dict[str, Any]] = []

    async def _async_update_data(self) -> dict[str, StudentData]:
        """Fetch recent activities for every student that is set up."""
        self.update_interval = compute_poll_interval(dict(self.config_entry.options))
        excluded = set(self.config_entry.options.get(CONF_EXCLUDED_STUDENTS, []))
        try:
            if not self._students:
                self._students = await self.api.async_get_students()
                self._school_names.update(await self.api.async_get_school_names())
            # The API filters dates in UTC; local evenings west of UTC are
            # already tomorrow there.
            end = dt_util.utcnow().date() + timedelta(days=1)
            start = end - timedelta(days=HISTORY_DAYS + 1)
            threads_by_student: dict[str, dict[str, Any]] = {}
            for thread in await self.api.async_get_message_threads():
                stu = thread.get("student")
                if not isinstance(stu, dict) or not stu.get("object_id"):
                    continue
                sid = str(stu["object_id"])
                parsed_msg = parse_thread_message(thread)
                if parsed_msg and sid not in threads_by_student:
                    threads_by_student[sid] = parsed_msg
            self.signup_sheets = await self.api.async_get_signup_sheets()
            for sheet in self.signup_sheets:
                sch = sheet.get("school")
                if isinstance(sch, dict) and sch.get("id") and sch.get("name"):
                    self._school_names.setdefault(str(sch["id"]), str(sch["name"]).strip())
            result: dict[str, StudentData] = {}
            for student in self._students:
                student_id = str(student["object_id"])
                name = (
                    f"{student.get('first_name') or ''} "
                    f"{student.get('last_name') or ''}"
                ).strip() or student_id
                school_id = student.get("school_id")
                if school_id and school_id not in self._school_names:
                    self._school_names[school_id] = (
                        await self.api.async_get_school_name(school_id)
                    )
                school = school_label(
                    school_id,
                    self._school_names.get(school_id),
                    student.get("enrollment_status"),
                )
                self.all_students[student_id] = (
                    f"{name} – {school}" if school else name
                )
                if student_id in excluded:
                    continue
                try:
                    activities = await self.api.async_get_activities(
                        student_id, start, end
                    )
                except BrightwheelForbiddenError:
                    _LOGGER.info(
                        "Skipping student %s (%s): no permission to read activities (e.g. Approved Pickup role)",
                        name,
                        student_id,
                    )
                    continue
                _LOGGER.debug(
                    "profile_photo type for %s: %s",
                    student_id,
                    type(student.get("profile_photo")).__name__,
                )
                forms = await self.api.async_get_submission_summaries(student_id)
                result[student_id] = StudentData(
                    student_id=student_id,
                    name=name,
                    activities=sort_activities(activities),
                    school_id=school_id,
                    school_name=self._school_names.get(school_id),
                    enrollment_status=student.get("enrollment_status"),
                    profile_photo_url=profile_photo_url(student),
                    latest_message=threads_by_student.get(student_id),
                    forms=forms,
                )
        except BrightwheelAuthError as err:
            raise ConfigEntryAuthFailed("Brightwheel login expired") from err
        except BrightwheelError as err:
            raise UpdateFailed(f"Error communicating with Brightwheel: {err}") from err
        return result
