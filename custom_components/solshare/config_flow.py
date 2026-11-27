"""Config flow for Allume SolShare integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SolShareClient, SolShareApiError, SolShareAuthError
from .const import (
    DOMAIN,
    CONF_PROPERTY_ID,
    CONF_SCAN_INTERVAL,
    CONF_BACKFILL_DAYS,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_BACKFILL_DAYS,
    MIN_SCAN_INTERVAL,
    MAX_SCAN_INTERVAL,
    MIN_BACKFILL_DAYS,
    MAX_BACKFILL_DAYS,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): str,
    }
)

STEP_REAUTH_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): str,
    }
)


async def validate_credentials(
    hass: HomeAssistant, email: str, password: str
) -> list[dict]:
    """Validate credentials and return list of properties."""
    session = async_get_clientsession(hass)
    client = SolShareClient(email=email, password=password, session=session)
    await client.authenticate()
    return await client.get_properties()


class SolShareConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Allume SolShare."""

    VERSION = 1

    def __init__(self) -> None:
        self._email: str = ""
        self._password: str = ""
        self._properties: list[dict] = []

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> SolShareOptionsFlow:
        """Return the options flow handler for this config entry."""
        return SolShareOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step: ask for email + password."""
        errors: dict[str, str] = {}

        if user_input is not None:
            email = user_input[CONF_EMAIL]
            password = user_input[CONF_PASSWORD]

            try:
                properties = await validate_credentials(self.hass, email, password)
            except SolShareAuthError:
                errors["base"] = "invalid_auth"
            except SolShareApiError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during SolShare setup")
                errors["base"] = "unknown"
            else:
                self._email = email
                self._password = password
                self._properties = properties

                if len(properties) == 0:
                    errors["base"] = "no_properties"
                elif len(properties) == 1:
                    # Only one property — select it automatically
                    prop = properties[0]
                    return await self._create_entry(prop)
                else:
                    # Multiple properties — ask user to pick one
                    return await self.async_step_pick_property()

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_pick_property(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick which property to use."""
        errors: dict[str, str] = {}

        if user_input is not None:
            property_id = user_input[CONF_PROPERTY_ID]
            prop = next(
                (p for p in self._properties if str(p["id"]) == str(property_id)),
                None,
            )
            if prop:
                return await self._create_entry(prop)
            errors["base"] = "unknown"

        # Build a selector of property_id → display label
        property_options = {
            str(p["id"]): p.get("address") or p.get("name") or f"Property {p['id']}"
            for p in self._properties
        }

        schema = vol.Schema(
            {vol.Required(CONF_PROPERTY_ID): vol.In(property_options)}
        )

        return self.async_show_form(
            step_id="pick_property",
            data_schema=schema,
            errors=errors,
        )

    async def _create_entry(self, prop: dict) -> ConfigFlowResult:
        """Create the config entry for the selected property."""
        await self.async_set_unique_id(str(prop["id"]))
        self._abort_if_unique_id_configured(
            updates={CONF_EMAIL: self._email, CONF_PASSWORD: self._password}
        )

        title = prop.get("address") or prop.get("name") or f"SolShare {prop['id']}"
        return self.async_create_entry(
            title=title,
            data={
                CONF_EMAIL: self._email,
                CONF_PASSWORD: self._password,
                CONF_PROPERTY_ID: prop["id"],
            },
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Triggered by ConfigEntryAuthFailed — ask the user to re-enter password."""
        self._email = entry_data.get(CONF_EMAIL, "")
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Prompt for the new password and validate it."""
        errors: dict[str, str] = {}

        if user_input is not None:
            password = user_input[CONF_PASSWORD]
            try:
                await validate_credentials(self.hass, self._email, password)
            except SolShareAuthError:
                errors["base"] = "invalid_auth"
            except SolShareApiError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during SolShare reauth")
                errors["base"] = "unknown"
            else:
                entry = self.hass.config_entries.async_get_entry(
                    self.context["entry_id"]
                )
                if entry is not None:
                    return self.async_update_reload_and_abort(
                        entry,
                        data_updates={CONF_PASSWORD: password},
                        reason="reauth_successful",
                    )
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_DATA_SCHEMA,
            description_placeholders={"email": self._email},
            errors=errors,
        )


class SolShareOptionsFlow(config_entries.OptionsFlow):
    """Options flow: scan interval + backfill days.

    Changes trigger a reload of the entry via the update listener wired
    up in async_setup_entry, so new values take effect immediately.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=60,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    ),
                ),
                vol.Required(
                    CONF_BACKFILL_DAYS,
                    default=current.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_BACKFILL_DAYS,
                        max=MAX_BACKFILL_DAYS,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="days",
                    ),
                ),
            }
        )

        return self.async_show_form(step_id="init", data_schema=schema)
