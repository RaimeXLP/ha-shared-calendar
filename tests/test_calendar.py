"""Tests of the calendar, through the API that the card uses."""

from collections.abc import AsyncGenerator
from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import pytest
from aiohttp import ClientSession
from caldav.collection import Calendar
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.core import HomeAssistant

BIRTHDAY = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Other//Device//EN
BEGIN:VEVENT
UID:oma
DTSTAMP:20200101T000000Z
SEQUENCE:3
SUMMARY:Oma
DESCRIPTION:Kuchen
CATEGORIES:Familie
X-OTHER:bleibt
DTSTART;VALUE=DATE:19461218
DTEND;VALUE=DATE:19461219
RRULE:FREQ=YEARLY;BYMONTH=12;BYMONTHDAY=18
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:Oma
TRIGGER:-P1D
END:VALARM
END:VEVENT
END:VCALENDAR
"""

# In winter 10:00, one lesson moved to 15:00 with a title of its own, one left out
LESSONS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Other//Device//EN
BEGIN:VTIMEZONE
TZID:Europe/Berlin
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
DTSTART:19700329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
DTSTART:19701025T030000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE
BEGIN:VEVENT
UID:kurs
DTSTAMP:20200101T000000Z
SUMMARY:Kurs
DTSTART;TZID=Europe/Berlin:20261009T100000
DTEND;TZID=Europe/Berlin:20261009T110000
RRULE:FREQ=WEEKLY;UNTIL=20261106T090000Z
EXDATE;TZID=Europe/Berlin:20261016T100000
END:VEVENT
BEGIN:VEVENT
UID:kurs
DTSTAMP:20200101T000000Z
RECURRENCE-ID;TZID=Europe/Berlin:20261030T100000
SUMMARY:Kurs (Ausflug)
DTSTART;TZID=Europe/Berlin:20261030T150000
DTEND;TZID=Europe/Berlin:20261030T170000
END:VEVENT
END:VCALENDAR
"""


class Board:
    """Does what the card does: read over HTTP, write over the WebSocket."""

    def __init__(self, entity_id: str, session: ClientSession, ws: Any) -> None:
        self.entity_id, self.session, self.ws = entity_id, session, ws
        self.last_id = 0

    async def events(self, start: str, end: str) -> list[dict[str, Any]]:
        response = await self.session.get(
            f"/api/calendars/{self.entity_id}"
            f"?start={quote(start + 'T00:00:00+01:00')}&end={quote(end + 'T00:00:00+01:00')}"
        )
        assert response.status == HTTPStatus.OK
        return await response.json()

    async def days(self, start: str, end: str) -> list[tuple[str, str]]:
        return [
            (e["start"].get("date") or e["start"]["dateTime"][:16], e["summary"])
            for e in await self.events(start, end)
        ]

    async def send(self, action: str, **data: Any) -> str | None:
        """Write and return the error, if any."""
        self.last_id += 1
        await self.ws.send_json(
            {
                "id": self.last_id,
                "type": f"calendar/event/{action}",
                "entity_id": self.entity_id,
                **data,
            }
        )
        reply = await self.ws.receive_json()
        return None if reply["success"] else reply["error"]["message"]


@pytest.fixture
async def board(hass: HomeAssistant, entity_id: str) -> AsyncGenerator[Board]:
    """Return the card's view of the calendar, signed in as a normal user."""
    user = await hass.auth.async_create_user("Panel", group_ids=[GROUP_ID_USER])
    refresh = await hass.auth.async_create_refresh_token(user, "http://test/")
    token = hass.auth.async_create_access_token(refresh)
    async with (
        ClientSession(
            f"http://127.0.0.1:{hass.http.server_port}",
            headers={"Authorization": f"Bearer {token}"},
        ) as session,
        session.ws_connect("/api/websocket") as ws,
    ):
        assert (await ws.receive_json())["type"] == "auth_required"
        await ws.send_json({"type": "auth", "access_token": token})
        assert (await ws.receive_json())["type"] == "auth_ok"
        yield Board(entity_id, session, ws)


def stored(calendar: Calendar, uid: str) -> str:
    """Return the event as another device gets it."""
    return calendar.get_event_by_uid(uid).data.replace("\r\n", "\n")


async def test_supports_writing(hass: HomeAssistant, entity_id: str) -> None:
    """The card decides by these features what it offers."""
    assert hass.states.get(entity_id).attributes["supported_features"] == 7


async def test_single_event(board: Board) -> None:
    """Create, change and delete an event."""
    day = ("2026-12-01", "2027-01-01")
    event = {
        "summary": "Arzt",
        "dtstart": "2026-12-21T10:00:00",
        "dtend": "2026-12-21T11:00:00",
    }
    assert await board.send("create", event={**event, "location": "Praxis"}) is None
    (item,) = await board.events(*day)
    assert item["location"] == "Praxis"

    moved = {
        "summary": "Zahnarzt",
        "dtstart": "2026-12-22T08:30:00",
        "dtend": "2026-12-22T09:00:00",
        "location": "",
    }
    assert await board.send("update", uid=item["uid"], event=moved) is None
    (item,) = await board.events(*day)
    assert item["start"] == {"dateTime": "2026-12-22T08:30:00+01:00"}
    assert (item["summary"], item["location"]) == ("Zahnarzt", None)

    all_day = {"summary": "Frei", "dtstart": "2026-12-23", "dtend": "2026-12-25"}
    assert await board.send("update", uid=item["uid"], event=all_day) is None
    (item,) = await board.events(*day)
    assert (item["start"], item["end"]) == (
        {"date": "2026-12-23"},
        {"date": "2026-12-25"},
    )

    assert await board.send("delete", uid=item["uid"]) is None
    assert await board.events(*day) == []


async def test_create_yearly(board: Board) -> None:
    """A birthday made on the board repeats every year."""
    event = {
        "summary": "Opa",
        "dtstart": "1944-02-01",
        "dtend": "1944-02-02",
        "rrule": "FREQ=YEARLY",
    }
    assert await board.send("create", event=event) is None
    assert await board.days("2026-01-01", "2028-01-01") == [
        ("2026-02-01", "Opa"),
        ("2027-02-01", "Opa"),
    ]


async def test_rename_birthday(board: Board, calendar: Calendar) -> None:
    """Every year gets the name, and everything else of the event stays."""
    calendar.add_event(BIRTHDAY)
    # The card looks up the beginning of the series like this
    assert (await board.days("1600-01-01", "2029-02-01"))[0] == ("1946-12-18", "Oma")
    before = calendar.get_event_by_uid("oma").icalendar_component["SEQUENCE"]
    event = {
        "summary": "Oma Erna",
        "description": "",
        "dtstart": "1946-12-18",
        "dtend": "1946-12-19",
    }
    assert await board.send("update", uid="oma", event=event) is None
    # Nextcloud finds nothing in a period that ends before 1970
    days = await board.days("1946-01-01", "1971-01-01")
    assert days == [(f"{year}-12-18", "Oma Erna") for year in range(1946, 1971)]
    data = stored(calendar, "oma")
    for line in ("CATEGORIES:Familie", "X-OTHER:bleibt", "TRIGGER:-P1D"):
        assert line in data
    assert "Kuchen" not in data
    assert f"SEQUENCE:{before + 1}\n" in data


async def test_move_birthday(board: Board, calendar: Calendar) -> None:
    """The date moves in every year, also into another month."""
    calendar.add_event(BIRTHDAY)
    await board.events("2026-12-01", "2027-01-01")
    event = {"summary": "Oma", "dtstart": "1947-01-02", "dtend": "1947-01-03"}
    assert await board.send("update", uid="oma", event=event) is None
    assert await board.days("2026-01-01", "2028-01-01") == [
        ("2026-01-02", "Oma"),
        ("2027-01-02", "Oma"),
    ]
    assert "DESCRIPTION:Kuchen" in stored(calendar, "oma")


async def test_change_lesson_time(board: Board, calendar: Calendar) -> None:
    """Exceptions and the last lesson stay, also after the clock change."""
    calendar.add_event(LESSONS)
    month = ("2026-10-01", "2026-12-01")
    assert await board.days(*month) == [
        ("2026-10-09T10:00", "Kurs"),
        ("2026-10-23T10:00", "Kurs"),
        ("2026-10-30T15:00", "Kurs (Ausflug)"),
        ("2026-11-06T10:00", "Kurs"),
    ]
    event = {
        "summary": "Yoga",
        "dtstart": "2026-10-09T18:00:00",
        "dtend": "2026-10-09T19:30:00",
    }
    assert await board.send("update", uid="kurs", event=event) is None
    assert await board.days(*month) == [
        ("2026-10-09T18:00", "Yoga"),
        ("2026-10-23T18:00", "Yoga"),
        ("2026-10-30T15:00", "Kurs (Ausflug)"),
        ("2026-11-06T18:00", "Yoga"),
    ]


async def test_delete_series(board: Board, calendar: Calendar) -> None:
    """Only the whole series can be deleted."""
    calendar.add_event(BIRTHDAY)
    (item,) = await board.events("2026-12-01", "2027-01-01")
    one = {"uid": "oma", "recurrence_id": item["recurrence_id"]}
    error = "A repeating event can only be changed or deleted as a whole series here."
    assert await board.send("delete", **one) == error
    assert await board.send("delete", **one, recurrence_range="THISANDFUTURE") == error
    event = {"summary": "X", "dtstart": "2026-12-18", "dtend": "2026-12-19"}
    assert await board.send("update", **one, event=event) == error
    assert "SUMMARY:Oma" in stored(calendar, "oma")

    assert await board.send("delete", uid="oma") is None
    assert await board.events("1946-01-01", "2030-01-01") == []


async def test_changed_elsewhere(board: Board, calendar: Calendar) -> None:
    """A newer version from another device is not overwritten or deleted."""
    calendar.add_event(BIRTHDAY)
    await board.events("2026-12-01", "2027-01-01")
    other = calendar.get_event_by_uid("oma")
    other.icalendar_component["DTSTART"].dt = other.icalendar_component.DTSTART.replace(
        year=1945
    )
    other.save()

    error = "The event was changed elsewhere in the meantime. Please open it again."
    event = {"summary": "Oma Erna", "dtstart": "1946-12-18", "dtend": "1946-12-19"}
    assert await board.send("update", uid="oma", event=event) == error
    assert await board.send("delete", uid="oma") == error
    assert "19451218" in stored(calendar, "oma")

    await board.events("2026-12-01", "2027-01-01")
    assert await board.send("delete", uid="oma") is None
    assert await board.send("delete", uid="oma") == (
        "The event no longer exists on the calendar server."
    )


async def test_changed_while_saving(
    hass: HomeAssistant,
    board: Board,
    calendar: Calendar,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server itself refuses when another device was faster by a moment."""
    from custom_components.shared_calendar import calendar as platform

    calendar.add_event(BIRTHDAY)
    await board.events("2026-12-01", "2027-01-01")
    original = platform.update_event

    def slow_update(*args: Any) -> None:
        other = calendar.get_event_by_uid("oma")
        other.icalendar_component["LOCATION"] = "Garten"
        other.save()
        original(*args)

    monkeypatch.setattr(platform, "update_event", slow_update)
    event = {"summary": "Oma Erna", "dtstart": "1946-12-18", "dtend": "1946-12-19"}
    assert "changed elsewhere" in await board.send("update", uid="oma", event=event)
    data = stored(calendar, "oma")
    assert "LOCATION:Garten" in data and "SUMMARY:Oma\n" in data


async def test_message_in_german(
    hass: HomeAssistant, board: Board, calendar: Calendar
) -> None:
    """The dialog shows the error as it is, so it has to be in the right language."""
    hass.config.language = "de"
    assert await board.send("delete", uid="nix") == (
        "Den Termin gibt es auf dem Kalenderserver nicht mehr."
    )
