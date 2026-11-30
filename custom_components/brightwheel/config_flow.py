"""Config flow for Brightwheel integration.

Modified 2026 by sNNNeaker: email/2FA login, new entities.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    BrightwheelApi,
    BrightwheelAuthError,
    BrightwheelConnectionError,
    BrightwheelError,
)
from .const import (
    CONF_CODE,
    CONF_COOKIE,
    CONF_CSRF,
    CONF_EMAIL,
    CONF_EXCLUDED_STUDENTS,
    CONF_GUARDIAN_ID,
    CONF_PASSWORD,
    CONF_STUDENTS,
    CONF_TOKEN,
    DOMAIN,
)
from .photo_source import (
    CONF_PHOTO_SOURCES,
    photo_fields,
    photo_schema,
    photo_sources_from_input,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class BrightwheelConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Brightwheel (email, password, emailed code)."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return BrightwheelOptionsFlow()

    def __init__(self) -> None:
        """Initialize; credentials live only in memory during the flow."""
        self._email: str = ""
        self._password: str = ""
        self._api: BrightwheelApi | None = None
        self._two_factor_required = False

    async def _async_start(self) -> str | None:
        """Start login. Return an error key or None."""
        self._api = BrightwheelApi(async_create_clientsession(self.hass))
        try:
            self._two_factor_required = await self._api.async_start_login(
                self._email, self._password
            )
        except BrightwheelAuthError:
            return "invalid_auth"
        except BrightwheelConnectionError:
            return "cannot_connect"
        except BrightwheelError:
            return "unknown"
        return None

    async def _async_next_after_start(self) -> ConfigFlowResult:
        if self._two_factor_required:
            return await self.async_step_two_factor()
        return await self._async_finish(None)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for email and password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._email = user_input[CONF_EMAIL].strip()
            self._password = user_input[CONF_PASSWORD]
            if error := await self._async_start():
                errors["base"] = error
            else:
                return await self._async_next_after_start()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_EMAIL, default=self._email): str,
                    vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
        )

    async def async_step_two_factor(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the emailed code."""
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._async_finish(user_input[CONF_CODE].strip(), errors)
            if result is not None:
                return result
        return self.async_show_form(
            step_id="two_factor",
            data_schema=vol.Schema({vol.Required(CONF_CODE): str}),
            errors=errors,
        )

    async def _async_finish(
        self, code: str | None, errors: dict[str, str] | None = None
    ) -> ConfigFlowResult | None:
        """Finish login, load students and create or update the entry.

        Without an errors dict (no 2FA), failures re-show the matching form.
        """
        local_errors = errors if errors is not None else {}
        assert self._api is not None
        try:
            creds = await self._api.async_finish_login(
                self._email, self._password, code
            )
            students = await self._api.async_get_students()
            if students and not creds.get("guardian_id"):
                creds["guardian_id"] = await self._api.async_get_guardian_id()
        except BrightwheelAuthError:
            local_errors["base"] = "invalid_code" if code else "invalid_auth"
        except BrightwheelConnectionError:
            local_errors["base"] = "cannot_connect"
        except BrightwheelError:
            local_errors["base"] = "unknown"
        else:
            if not students:
                local_errors["base"] = "no_students"
        if local_errors:
            if errors is not None:
                return None
            return self.async_show_form(
                step_id="reauth_confirm" if self.source == SOURCE_REAUTH else "user",
                data_schema=self._password_schema(),
                description_placeholders={"email": self._email},
                errors=local_errors,
            )

        data = {
            CONF_EMAIL: self._email,
            CONF_TOKEN: creds["token"],
            CONF_COOKIE: creds["cookie"],
            CONF_CSRF: creds["csrf"],
            CONF_GUARDIAN_ID: creds["guardian_id"],
        }
        self._password = ""
        await self.async_set_unique_id(creds["guardian_id"])
        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates=data
            )
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=self._email, data=data)

    def _password_schema(self) -> vol.Schema:
        if self.source == SOURCE_REAUTH:
            return vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR})
        return vol.Schema(
            {
                vol.Required(CONF_EMAIL, default=self._email): str,
                vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
            }
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password again."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        self._email = entry.data[CONF_EMAIL]
        if user_input is not None:
            self._password = user_input[CONF_PASSWORD]
            if error := await self._async_start():
                errors["base"] = error
            else:
                return await self._async_next_after_start()
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            description_placeholders={"email": self._email},
            errors=errors,
        )


def _photo_students(
    hass: HomeAssistant, entry: ConfigEntry
) -> list[tuple[str, str, str, str]]:
    """Return (student id, device identifier, name, photo unique id) per student."""
    coordinator = entry.runtime_data
    return [
        (
            student_id,
            student_id,
            student.name,
            f"{student_id}_profile_photo",
        )
        for student_id, student in coordinator.data.items()
    ]


class BrightwheelOptionsFlow(OptionsFlow):
    """Options: which students are set up, and their photo sources."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options menu."""
        return self.async_show_menu(step_id="init", menu_options=["students", "photos"])

    async def async_step_students(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose which students of the account are set up."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        students = self.config_entry.runtime_data.all_students
        if not students:
            return self.async_abort(reason="no_students")
        excluded = set(self.config_entry.options.get(CONF_EXCLUDED_STUDENTS, []))
        errors: dict[str, str] = {}
        if user_input is not None:
            selected = set(user_input.get(CONF_STUDENTS) or [])
            if not selected:
                errors["base"] = "no_student_selected"
            else:
                return self.async_create_entry(
                    data={
                        **self.config_entry.options,
                        CONF_EXCLUDED_STUDENTS: sorted(set(students) - selected),
                    }
                )
        options = [
            SelectOptionDict(value=student_id, label=label)
            for student_id, label in sorted(
                students.items(), key=lambda item: item[1].casefold()
            )
        ]
        return self.async_show_form(
            step_id="students",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_STUDENTS,
                        default=[sid for sid in students if sid not in excluded],
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_photos(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the photo source of every student on one form."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        fields = photo_fields(
            self.hass, DOMAIN, _photo_students(self.hass, self.config_entry)
        )
        if not fields:
            return self.async_abort(reason="no_students")
        sources = self.config_entry.options.get(CONF_PHOTO_SOURCES, {})
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    CONF_PHOTO_SOURCES: photo_sources_from_input(
                        fields, sources, user_input
                    ),
                }
            )
        return self.async_show_form(
            step_id="photos", data_schema=photo_schema(fields, sources)
        )
