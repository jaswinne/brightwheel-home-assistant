"""Image platform for Brightwheel.

Added 2026 by sNNNeaker.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .coordinator import BrightwheelConfigEntry, BrightwheelCoordinator
from .data import latest_photo
from .entity import BrightwheelEntity
from .photo_source import (
    ATTR_PHOTO_SOURCE,
    CONF_PHOTO_SOURCES,
    async_fetch_source_image,
    source_last_updated,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BrightwheelConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up image entities."""
    coordinator = entry.runtime_data
    entities: list[ImageEntity] = []
    for student_id in coordinator.data:
        entities.append(BrightwheelLatestPhoto(coordinator, student_id))
        entities.append(BrightwheelProfilePhoto(coordinator, student_id))
    async_add_entities(entities)


class BrightwheelLatestPhoto(BrightwheelEntity, ImageEntity):
    """The newest photo of the child."""

    def __init__(self, coordinator: BrightwheelCoordinator, student_id: str) -> None:
        """Initialize."""
        BrightwheelEntity.__init__(self, coordinator, student_id, "latest_photo")
        ImageEntity.__init__(self, coordinator.hass)
        self._update_image()

    def _update_image(self) -> None:
        student = self.student
        url, when = latest_photo(student.activities) if student else (None, None)
        if url != self._attr_image_url:
            self._attr_image_url = url
            self._cached_image = None
        self._attr_image_last_updated = when

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose the current photo URL for downstream automations."""
        if self._attr_image_url:
            return {"photo_url": self._attr_image_url}
        return None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh the photo, then write state."""
        self._update_image()
        super()._handle_coordinator_update()


class BrightwheelProfilePhoto(BrightwheelEntity, ImageEntity):
    """The profile photo of the child, or the picture of another image entity."""

    def __init__(self, coordinator: BrightwheelCoordinator, student_id: str) -> None:
        """Initialize."""
        BrightwheelEntity.__init__(self, coordinator, student_id, "profile_photo")
        ImageEntity.__init__(self, coordinator.hass)
        self._photo_source: str | None = (
            coordinator.config_entry.options.get(CONF_PHOTO_SOURCES, {}).get(
                student_id
            )
        )
        student = self.student
        self._attr_image_url = student.profile_photo_url if student else None
        if self._attr_image_url:
            self._attr_image_last_updated = dt_util.utcnow()

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Name the picked source entity, if any."""
        if self._photo_source:
            return {ATTR_PHOTO_SOURCE: self._photo_source}
        return None

    async def async_added_to_hass(self) -> None:
        """Follow the picked source entity."""
        await super().async_added_to_hass()
        if self._photo_source:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self._photo_source], self._async_source_changed
                )
            )
            self._sync_from_source(self.hass.states.get(self._photo_source))

    def _sync_from_source(self, state: Any) -> bool:
        """Take over the update time of the source. Return True if it changed."""
        value = source_last_updated(state.state if state else None)
        new = dt_util.parse_datetime(value) if value else None
        if new == self._attr_image_last_updated:
            return False
        self._attr_image_last_updated = new
        return True

    @callback
    def _async_source_changed(self, event: Event[EventStateChangedData]) -> None:
        """Write state when the source picture changed."""
        if self._sync_from_source(event.data["new_state"]):
            self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh the own photo (unless a source is set), then write state."""
        if not self._photo_source:
            student = self.student
            url = student.profile_photo_url if student else None
            if url != self._attr_image_url:
                self._attr_image_url = url
                self._cached_image = None
                self._attr_image_last_updated = dt_util.utcnow()
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        """Return the picture bytes."""
        if self._photo_source:
            result = await async_fetch_source_image(
                self.hass, self._photo_source, self.entity_id
            )
            if result is None:
                return None
            self._attr_content_type = result[1]
            return result[0]
        if not self._attr_image_url:
            return None
        return await super().async_image()
