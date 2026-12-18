"""Changes to stored calendar events, independent of Home Assistant and the server.

An event is stored as one object: the event itself and, for a recurring one,
an override for every occurrence that was changed on its own. Whatever cannot
be changed without risking a broken series is refused.
"""

from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any, NamedTuple

import icalendar
from icalendar.prop import vDDDLists, vRecur

TEXT_FIELDS = ("summary", "description", "location")
# Rules that name the day themselves and so cannot simply be moved along
DAY_RULES = ("BYDAY", "BYWEEKNO", "BYYEARDAY", "BYSETPOS")


class Shown(NamedTuple):
    """The version of an event that the calendar showed."""

    summary: str
    description: str
    location: str
    sequence: int
    modified: datetime | None


class NotSupported(Exception):
    """A change that is refused; the key names the message for the user."""

    def __init__(self, key: str) -> None:
        """Keep the translation key."""
        super().__init__(key)
        self.key = key


def get_series(components: list[icalendar.Event]) -> icalendar.Event:
    """Return the event itself, which may follow its overrides."""
    for component in components:
        if "RECURRENCE-ID" not in component:
            return component
    # Just one occurrence of a series kept elsewhere, like an invitation to it
    raise NotSupported("occurrence_not_supported")


def is_recurring(series: icalendar.Event) -> bool:
    """Return whether an event repeats."""
    return "RRULE" in series or "RDATE" in series


def get_shown(component: icalendar.Event) -> Shown:
    """Return the version of a stored event."""
    modified = component.get("LAST-MODIFIED")
    return Shown(
        *(str(component.get(key, "")) for key in TEXT_FIELDS),
        int(component.get("SEQUENCE", 0)),
        _as_utc(modified.dt) if modified else None,
    )


def _as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def check_scope(
    series: icalendar.Event,
    recurrence_id: str | None,
    recurrence_range: str | None,
    local: tzinfo,
) -> None:
    """Refuse a change to only a part of a series.

    Without a recurrence id the whole series is meant. "This and following" from
    the first occurrence on is the whole series as well.
    """
    if not recurrence_id or not is_recurring(series):
        return
    start = series.DTSTART
    try:
        wanted: date | datetime = (
            datetime.fromisoformat(recurrence_id)
            if isinstance(start, datetime)
            else date.fromisoformat(recurrence_id[:10])
        )
    except ValueError:
        raise NotSupported("occurrence_not_supported") from None
    if recurrence_range != "THISANDFUTURE" or _instant(wanted, local) != _instant(
        start, local
    ):
        raise NotSupported("occurrence_not_supported")


def update_event(
    components: list[icalendar.Event], event: dict[str, Any], local: tzinfo
) -> None:
    """Change an event, a recurring one as a whole.

    `event` has the new dtstart and dtend. Other fields are kept when they are
    missing and removed when they are empty.
    """
    series = get_series(components)
    start, end = event["dtstart"], event["dtend"]
    recurring = is_recurring(series)
    if rule := event.get("rrule"):
        new_rule = vRecur.from_ical(rule)
        if recurring and (
            "RRULE" not in series or series["RRULE"].to_ical() != new_rule.to_ical()
        ):
            raise NotSupported("rule_not_supported")
        if not recurring:
            series.add("rrule", new_rule)

    same_times = _same_minute(start, series.DTSTART, local) and _same_minute(
        end, get_end(series), local
    )
    if not same_times:
        if recurring:
            _move_series(components, series, start, end, local)
        else:
            _set_times(
                series,
                _like(start, series.DTSTART, local),
                _like(end, series.DTSTART, local),
            )

    for key in TEXT_FIELDS:
        if key not in event:
            continue
        old = str(series.get(key, ""))
        if event[key] == old:
            continue
        # An override keeps a text of its own, otherwise it follows the series
        for component in components:
            if component is series or str(component.get(key, "")) == old:
                component.pop(key, None)
                if event[key]:
                    component.add(key, event[key])

    # Other devices recognise the newer version by these
    now = datetime.now(UTC).replace(microsecond=0)
    for key in ("LAST-MODIFIED", "DTSTAMP"):
        series.pop(key, None)
        series.add(key, now)


def get_end(component: icalendar.Event) -> date | datetime:
    """Return the end of an event, exclusive for an all-day one."""
    start = component.DTSTART
    if "DTEND" in component:
        end = component["DTEND"].dt
    elif "DURATION" in component:
        end = start + component["DURATION"].dt
    else:
        end = start if isinstance(start, datetime) else start + timedelta(days=1)
    if not isinstance(end, datetime) and end == start:
        end += timedelta(days=1)
    return end


def _instant(value: date | datetime, local: tzinfo) -> date | datetime:
    """Return a comparable value: a UTC time, or the date of an all-day event."""
    if not isinstance(value, datetime):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=local)
    return value.astimezone(UTC)


def _same_minute(
    value: date | datetime, stored: date | datetime, local: tzinfo
) -> bool:
    """Return whether a time sent from a form, in whole minutes, is the stored one."""
    if isinstance(value, datetime) != isinstance(stored, datetime):
        return False
    value, stored = _instant(value, local), _instant(stored, local)
    if isinstance(value, datetime) and isinstance(stored, datetime):
        return value.replace(second=0, microsecond=0) == stored.replace(
            second=0, microsecond=0
        )
    return value == stored


def _like(
    value: date | datetime, stored: date | datetime, local: tzinfo
) -> date | datetime:
    """Write a time in the time zone the event already uses."""
    if not isinstance(value, datetime):
        return value
    value = value if value.tzinfo else value.replace(tzinfo=local)
    if not isinstance(stored, datetime):
        return value.astimezone(UTC)
    if stored.tzinfo is None:
        return value.astimezone(local).replace(tzinfo=None)
    value = value.astimezone(stored.tzinfo)
    # The second of two repeated hours can only be told apart in UTC
    return value.astimezone(UTC) if value.fold else value


def _set_times(
    component: icalendar.Event, start: date | datetime, end: date | datetime
) -> None:
    for key, value in (("DTSTART", start), ("DTEND", end)):
        component.pop(key, None)
        component.add(key, value)
    component.pop("DURATION", None)


def _move_series(
    components: list[icalendar.Event],
    series: icalendar.Event,
    start: date | datetime,
    end: date | datetime,
    local: tzinfo,
) -> None:
    """Move a whole series, with its exceptions, overrides and end."""
    old = series.DTSTART
    timed = isinstance(old, datetime)
    if isinstance(start, datetime) != timed:
        raise NotSupported("all_day_change_not_supported")
    if timed:
        zone = old.tzinfo or local
        start, end = start.astimezone(zone), end.astimezone(zone)
        old_day, new_day = old.date(), start.date()
        old_time, new_time = old.time(), start.time()
    else:
        old_day, new_day = old, start
        old_time = new_time = time()

    if rule := series.get("RRULE"):
        rules = rule if isinstance(rule, list) else [rule]
        if len(rules) > 1:
            raise NotSupported("rule_not_supported")
    else:
        rules = []
    if old_day != new_day:
        if not rules:
            raise NotSupported("day_not_supported")
        _move_yearly_rule(rules[0], old_day, new_day)

    def move_day(day: date) -> date | None:
        """Return the new day of an occurrence, None if that year has no such day."""
        if old_day == new_day:
            return day
        try:
            return date(
                day.year + new_day.year - old_day.year, new_day.month, new_day.day
            )
        except ValueError:
            return None

    def move(value: date | datetime) -> date | datetime | None:
        """Return the new time of an occurrence, written the way it was."""
        if not isinstance(value, datetime):
            return move_day(value)
        if not timed:
            return value
        in_zone = value.astimezone(zone) if value.tzinfo else value
        if (day := move_day(in_zone.date())) is None:
            return None
        moved = datetime.combine(day, new_time, in_zone.tzinfo)
        return moved.astimezone(value.tzinfo) if value.tzinfo else moved

    duration = end - start
    for component in components:
        if component is series:
            continue
        planned = component["RECURRENCE-ID"].dt
        if (moved := move(planned)) is None:
            raise NotSupported("day_not_supported")
        own_start = component.DTSTART
        follows = _instant(own_start, local) == _instant(planned, local)
        component.pop("RECURRENCE-ID")
        component.add("RECURRENCE-ID", moved)
        if follows:
            new_start = move(own_start)
            assert new_start is not None
            _set_times(component, new_start, new_start + duration)

    for key in ("EXDATE", "RDATE"):
        if key not in series:
            continue
        stored = series.pop(key)
        for entry in stored if isinstance(stored, list) else [stored]:
            values = [item.dt for item in entry.dts]
            if any(isinstance(value, tuple) for value in values):
                raise NotSupported("rule_not_supported")
            if kept := [
                moved for value in values if (moved := move(value)) is not None
            ]:
                series.add(key, vDDDLists(kept) if len(kept) > 1 else kept[0])

    if rules and (until := rules[0].get("UNTIL")):
        rules[0]["UNTIL"] = [
            _move_until(
                until[0], old_day, old_time, move_day, timed, zone if timed else None
            )
        ]

    if timed and old.tzinfo is None:
        start, end = start.replace(tzinfo=None), end.replace(tzinfo=None)
    _set_times(series, start, end)


def _move_yearly_rule(rule: vRecur, old_day: date, new_day: date) -> None:
    """Point a yearly rule at another day; other rules name their days themselves."""
    if rule.get("FREQ", [""])[0] != "YEARLY" or any(key in rule for key in DAY_RULES):
        raise NotSupported("day_not_supported")
    for key, old in (("BYMONTH", old_day.month), ("BYMONTHDAY", old_day.day)):
        if key not in rule:
            continue
        values = rule[key] if isinstance(rule[key], list) else [rule[key]]
        if [int(value) for value in values] != [old]:
            raise NotSupported("day_not_supported")
    for key, new in (("BYMONTH", new_day.month), ("BYMONTHDAY", new_day.day)):
        if key in rule:
            rule[key] = [new]


def _move_until(
    until: date | datetime,
    old_day: date,
    old_time: time,
    move_day: Any,
    timed: bool,
    zone: tzinfo | None,
) -> date | datetime:
    """Return the new end of a series, so that it keeps its last occurrence."""
    local_until = until
    if isinstance(until, datetime):
        if zone and until.tzinfo:
            local_until = until.astimezone(zone)
        last = local_until.date()
        if timed and local_until.time() < old_time.replace(microsecond=0):
            last -= timedelta(days=1)
    else:
        last = until
    if move_day(last) != last:
        # Yearly and moved: the last year that still has an occurrence
        year = (
            last.year
            if (last.month, last.day) >= (old_day.month, old_day.day)
            else last.year - 1
        )
        # 29 February: any year without it ends the day before just as well
        for back in range(8):
            try:
                planned = date(year - back, old_day.month, old_day.day)
            except ValueError:
                continue
            if (moved := move_day(planned)) is not None:
                last = moved
                break
    if not isinstance(until, datetime):
        return last
    end_of_day = datetime.combine(last, time(23, 59, 59), zone)
    return (
        end_of_day.astimezone(UTC)
        if until.tzinfo and zone
        else end_of_day.replace(tzinfo=until.tzinfo)
    )
