"""Calendars of Shared Calendar.

Based on the CalDAV integration of Home Assistant (Apache License 2.0),
extended by changing and deleting events.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from functools import partial
from typing import Any, cast, override

from caldav.calendarobjectresource import Event
from caldav.lib.error import (
    DAVError,
    ETagMismatchError,
    NotFoundError,
    ScheduleTagMismatchError,
)
from caldav.lib.http_sync import requests as caldav_requests
from homeassistant.components.calendar import (
    ENTITY_ID_FORMAT,
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import async_generate_entity_id
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.translation import async_get_translations
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import CalDavConfigEntry
from .api import async_get_calendar_color, calendars_supporting
from .const import DOMAIN
from .coordinator import CalDavUpdateCoordinator
from .events import (
    NotSupported,
    check_scope,
    get_series,
    get_shown,
    update_event,
)

_LOGGER = logging.getLogger(__name__)

# Number of days to look ahead for the next event
DAYS = 7

# Only calendars that support this component type
SUPPORTED_COMPONENT = "VEVENT"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CalDavConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the calendars of a config entry."""
    async_add_entities(
        [
            SharedCalendarEntity(
                calendar_name,
                async_generate_entity_id(ENTITY_ID_FORMAT, calendar_name, hass=hass),
                CalDavUpdateCoordinator(
                    hass,
                    entry,
                    calendar=calendar,
                    calendar_name=calendar_name,
                    days=DAYS,
                    include_all_day=True,
                    search=None,
                ),
                unique_id=f"{entry.entry_id}-{calendar.id}",
            )
            for calendar, calendar_name in calendars_supporting(
                entry.runtime_data.calendars, SUPPORTED_COMPONENT
            )
            if calendar_name
        ],
        True,
    )


class SharedCalendarEntity(CoordinatorEntity[CalDavUpdateCoordinator], CalendarEntity):
    """A calendar on a CalDAV server that can be read and written."""

    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT
        | CalendarEntityFeature.UPDATE_EVENT
        | CalendarEntityFeature.DELETE_EVENT
    )

    def __init__(
        self,
        name: str,
        entity_id: str,
        coordinator: CalDavUpdateCoordinator,
        unique_id: str,
    ) -> None:
        """Create the calendar."""
        super().__init__(coordinator)
        self.entity_id = entity_id
        self._event: CalendarEvent | None = None
        self._attr_name = name
        self._attr_unique_id = unique_id

    @override
    async def async_prepare_to_add_to_hass(self) -> None:
        """Read the server color of a calendar that has no entity yet."""
        await super().async_prepare_to_add_to_hass()
        if er.async_get(self.hass).async_get_entity_id(
            self.platform.domain, self.platform.platform_name, cast(str, self.unique_id)
        ):
            return
        try:
            self._attr_initial_color = await async_get_calendar_color(
                self.hass, self.coordinator.calendar
            )
        except (caldav_requests.exceptions.RequestException, DAVError) as err:
            _LOGGER.debug("Cannot read the color of %s: %s", self.name, err)

    @property
    @override
    def event(self) -> CalendarEvent | None:
        """Return the next upcoming event."""
        return self._event

    @override
    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Get all events in a specific time frame."""
        return await self.coordinator.async_get_events(hass, start_date, end_date)

    @override
    async def async_create_event(self, **kwargs: Any) -> None:
        """Create a new event."""
        item = {key: kwargs[key] for key in ("summary", "dtstart", "dtend")}
        item |= {
            key: value
            for key in ("description", "location", "rrule")
            if (value := kwargs.get(key))
        }
        await self._async_write(partial(self.coordinator.calendar.add_event, **item))

    @override
    async def async_update_event(
        self,
        uid: str,
        event: dict[str, Any],
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        """Change an event, a recurring one as a whole."""
        await self._async_write(
            partial(self._update, uid, event, recurrence_id, recurrence_range)
        )

    @override
    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        """Delete an event, a recurring one as a whole."""
        await self._async_write(
            partial(self._delete, uid, recurrence_id, recurrence_range)
        )

    def _update(
        self,
        uid: str,
        event: dict[str, Any],
        recurrence_id: str | None,
        recurrence_range: str | None,
    ) -> None:
        """Fetch the event, change it and save it."""
        item, components = self._fetch(uid, recurrence_id, recurrence_range)
        update_event(components, event, dt_util.get_default_time_zone())
        # Without this only the first component would be saved for an override
        item.save(only_this_recurrence=False)
        self.coordinator.shown[uid] = {get_shown(part) for part in components}

    def _delete(
        self, uid: str, recurrence_id: str | None, recurrence_range: str | None
    ) -> None:
        """Fetch the event and delete exactly that version."""
        item, _ = self._fetch(uid, recurrence_id, recurrence_range)
        etag = item.etag
        if_match = bool(item.schedule_tag or (etag and not etag.startswith("W/")))
        item.delete(if_match=if_match, precondition="etag")
        self.coordinator.shown.pop(uid, None)

    def _fetch(
        self, uid: str, recurrence_id: str | None, recurrence_range: str | None
    ) -> tuple[Event, list[Any]]:
        """Return the stored event, if it may be changed."""
        item = cast(Event, self.coordinator.calendar.get_event_by_uid(uid))
        components = item.icalendar_instance.walk("VEVENT")
        series = get_series(components)
        check_scope(
            series, recurrence_id, recurrence_range, dt_util.get_default_time_zone()
        )
        shown = self.coordinator.shown.get(uid)
        if shown and shown.isdisjoint(get_shown(part) for part in components):
            raise NotSupported("event_changed")
        return item, components

    async def _async_write(self, target: Callable[[], Any]) -> None:
        """Write to the server and show the result at once."""
        key: str | None = None
        cause: Exception | None = None
        try:
            await self.hass.async_add_executor_job(target)
        except NotSupported as err:
            key, cause = err.key, err
        except NotFoundError as err:
            key, cause = "event_not_found", err
        except (ETagMismatchError, ScheduleTagMismatchError) as err:
            key, cause = "event_changed", err
        except (caldav_requests.exceptions.RequestException, DAVError) as err:
            _LOGGER.debug("Writing to %s failed: %s", self.name, err)
            key, cause = "request_error", err
        if key in (None, "event_changed", "event_not_found"):
            await self.coordinator.async_request_refresh()
            self.async_update_event_listeners()
        if key is not None:
            raise HomeAssistantError(await self._async_message(key)) from cause

    async def _async_message(self, key: str) -> str:
        """Return an error in Home Assistant's language.

        The calendar dialogs show the plain error text, which Home Assistant
        would otherwise always send in English.
        """
        texts = await async_get_translations(
            self.hass, self.hass.config.language, "exceptions", {DOMAIN}
        )
        return texts.get(f"component.{DOMAIN}.exceptions.{key}.message", key)

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Update event data."""
        self._event = self.coordinator.data
        super()._handle_coordinator_update()

    @override
    async def async_added_to_hass(self) -> None:
        """Take over the data that is already there."""
        await super().async_added_to_hass()
        self._handle_coordinator_update()
