"""Tests of the changes to stored events."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import icalendar
import pytest
import recurring_ical_events

from custom_components.shared_calendar.events import (
    NotSupported,
    check_scope,
    update_event,
)

BERLIN = ZoneInfo("Europe/Berlin")


def make(*events: str) -> icalendar.Calendar:
    """Return a calendar object from the lines of its events."""
    body = "".join(
        f"BEGIN:VEVENT\nUID:x\nDTSTAMP:20200101T000000Z\n{e.strip()}\nEND:VEVENT\n"
        for e in events
    )
    return icalendar.Calendar.from_ical(
        f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:x\n{body}END:VCALENDAR\n".replace(
            "\n", "\r\n"
        )
    )


def change(cal: icalendar.Calendar, start, end, **event) -> icalendar.Calendar:
    """Change an event and read back what would be stored."""
    update_event(cal.walk("VEVENT"), {"dtstart": start, "dtend": end, **event}, BERLIN)
    return icalendar.Calendar.from_ical(cal.to_ical())


def starts(cal: icalendar.Calendar, first: int, last: int) -> list[date]:
    """Return when the event takes place."""
    found = recurring_ical_events.of(cal).between(
        date(first, 1, 1), date(last + 1, 1, 1)
    )
    return sorted(e.DTSTART for e in found)


def yearly(day: str, rule: str = "", *more: str) -> icalendar.Calendar:
    """Return an all-day event of one day that repeats every year."""
    return make(
        f"SUMMARY:A\nDTSTART;VALUE=DATE:{day}\nRRULE:FREQ=YEARLY{rule}\n"
        + "\n".join(more)
    )


DAY = timedelta(days=1)


@pytest.mark.parametrize("until", ["20281218", "20281218T225959Z", "20290301"])
def test_moved_series_keeps_its_last_year(until: str) -> None:
    """The end of a series still lets the same number of years through."""
    for new in (date(2020, 12, 24), date(2020, 11, 3), date(2021, 1, 5)):
        cal = change(yearly("20201218", f";UNTIL={until}"), new, new + DAY)
        assert len(starts(cal, 2020, 2035)) == 9


def test_moved_series_keeps_exceptions() -> None:
    """A year that was left out is still left out."""
    cal = yearly(
        "20201218", "", "EXDATE;VALUE=DATE:20221218", "EXDATE;VALUE=DATE:20231218"
    )
    cal = change(cal, date(2020, 12, 20), date(2020, 12, 21))
    assert [d.year for d in starts(cal, 2020, 2025)] == [2020, 2021, 2024, 2025]


def test_moved_series_takes_overrides_along() -> None:
    """A year with its own title moves too and is not shown twice."""
    cal = make(
        "SUMMARY:A\nDTSTART;VALUE=DATE:20201218\nRRULE:FREQ=YEARLY",
        "SUMMARY:80!\nRECURRENCE-ID;VALUE=DATE:20221218\nDTSTART;VALUE=DATE:20221218",
    )
    cal = change(cal, date(2020, 12, 20), date(2020, 12, 21), summary="B")
    assert starts(cal, 2021, 2023) == [date(y, 12, 20) for y in (2021, 2022, 2023)]
    assert [str(e["SUMMARY"]) for e in cal.walk("VEVENT")] == ["B", "80!"]


def test_leap_day() -> None:
    """A series may leave 29 February."""
    cal = change(yearly("20200229"), date(2020, 3, 1), date(2020, 3, 2))
    assert len(starts(cal, 2020, 2023)) == 4


@pytest.mark.parametrize(
    "rule", [";BYDAY=3FR;BYMONTH=12", ";BYMONTH=6,12", ";BYMONTHDAY=18,19"]
)
def test_rules_that_name_other_days(rule: str) -> None:
    """Such a series cannot be moved by date, but renamed."""
    cal = yearly("20201218", rule)
    with pytest.raises(NotSupported):
        change(cal, date(2020, 12, 20), date(2020, 12, 21))
    cal = change(cal, date(2020, 12, 18), date(2020, 12, 19), summary="B")
    assert str(cal.walk("VEVENT")[0]["SUMMARY"]) == "B"


def test_refused_changes() -> None:
    """Nothing that would break a series is written."""
    weekly = (
        "SUMMARY:A\nDTSTART:20201218T100000Z\nDTEND:20201218T110000Z\nRRULE:FREQ=WEEKLY"
    )
    start = datetime(2020, 12, 18, 11, tzinfo=BERLIN)
    hour = timedelta(hours=1)
    for new, end, extra in (
        (start + DAY, start + DAY + hour, {}),
        (date(2020, 12, 18), date(2020, 12, 19), {}),
        (start, start + hour, {"rrule": "FREQ=DAILY"}),
    ):
        with pytest.raises(NotSupported):
            change(make(weekly), new, end, **extra)
    with pytest.raises(NotSupported):
        change(
            make("SUMMARY:A\nRECURRENCE-ID:20201218T100000Z\nDTSTART:20201218T100000Z"),
            start,
            start + hour,
        )


def test_event_keeps_its_time_zone() -> None:
    """A changed time is stored in the zone of the event."""
    cal = make(
        "SUMMARY:A\nDTSTART;TZID=America/New_York:20261218T100000\nDURATION:PT1H\nRRULE:FREQ=WEEKLY"
    )
    cal = change(
        cal,
        datetime(2026, 12, 18, 17, tzinfo=BERLIN),
        datetime(2026, 12, 18, 19, tzinfo=BERLIN),
    )
    (event,) = cal.walk("VEVENT")
    assert event["DTSTART"].params["TZID"] == "America/New_York"
    assert event.DTSTART.hour == 11 and event["DTEND"].dt.hour == 13
    assert "DURATION" not in event


def test_unchanged_times_are_not_touched() -> None:
    """Renaming keeps a floating time and its seconds as they are."""
    cal = make("SUMMARY:A\nDTSTART:20261218T100030\nDTEND:20261218T110030")
    cal = change(
        cal,
        datetime(2026, 12, 18, 10, tzinfo=BERLIN),
        datetime(2026, 12, 18, 11, tzinfo=BERLIN),
        summary="B",
    )
    assert b"DTSTART:20261218T100030\r\n" in cal.to_ical()


def test_scope() -> None:
    """The first occurrence and all following are the whole series."""
    (series,) = yearly("20201218").walk("VEVENT")
    check_scope(series, None, None, BERLIN)
    check_scope(series, "2020-12-18", "THISANDFUTURE", BERLIN)
    for args in (("2020-12-18", ""), ("2021-12-18", "THISANDFUTURE"), ("quatsch", "")):
        with pytest.raises(NotSupported):
            check_scope(series, *args, BERLIN)
