"""The Brightwheel integration.

Modified 2026 by sNNNeaker: email/2FA login, new entities.
Enhanced fork: persist rotated session cookies/CSRF back to ConfigEntry.
"""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import BrightwheelApi
from .const import (
    CONF_COOKIE,
    CONF_CSRF,
    CONF_EXCLUDED_STUDENTS,
    CONF_GUARDIAN_ID,
    CONF_TOKEN,
    DOMAIN,
)
from .coordinator import BrightwheelConfigEntry, BrightwheelCoordinator

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.EVENT,
    Platform.IMAGE,
    Platform.SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: BrightwheelConfigEntry) -> bool:
    """Set up Brightwheel from a config entry."""

    def _persist_credentials(updated: dict[str, str | None]) -> None:
        new_data = dict(entry.data)
        changed = False
        for key, conf_key in (
            ("token", CONF_TOKEN),
            ("cookie", CONF_COOKIE),
            ("csrf", CONF_CSRF),
            ("guardian_id", CONF_GUARDIAN_ID),
        ):
            val = updated.get(key)
            if val and new_data.get(conf_key) != val:
                new_data[conf_key] = val
                changed = True
        if changed:
            hass.config_entries.async_update_entry(entry, data=new_data)

    api = BrightwheelApi(
        async_create_clientsession(hass),
        token=entry.data.get(CONF_TOKEN),
        cookie=entry.data.get(CONF_COOKIE),
        csrf=entry.data.get(CONF_CSRF),
        guardian_id=entry.data.get(CONF_GUARDIAN_ID),
        on_credentials_updated=_persist_credentials,
    )
    coordinator = BrightwheelCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    _remove_excluded_devices(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Reload only when the options change (token/cookie updates modify entry.data).
    options_at_setup = dict(entry.options)

    async def _async_options_updated(
        hass: HomeAssistant, updated_entry: BrightwheelConfigEntry
    ) -> None:
        """Reload the entry if its options changed."""
        if dict(updated_entry.options) != options_at_setup:
            hass.config_entries.async_schedule_reload(updated_entry.entry_id)

    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: BrightwheelConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _student_ids(device: dr.DeviceEntry) -> set[str]:
    """Return the student ids a device stands for."""
    return {identifier for domain, identifier in device.identifiers if domain == DOMAIN}


def _remove_excluded_devices(hass: HomeAssistant, entry: BrightwheelConfigEntry) -> None:
    """Remove the devices of students the user left out in the options."""
    excluded = set(entry.options.get(CONF_EXCLUDED_STUDENTS, []))
    if not excluded:
        return
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if _student_ids(device) & excluded:
            registry.async_update_device(
                device.id, remove_config_entry_id=entry.entry_id
            )


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: BrightwheelConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow deleting a device whose student is not set up (any more)."""
    return not _student_ids(device) & set(entry.runtime_data.data or {})
