# Shared Calendar

*[Deutsch](README.de.md)*

A Home Assistant integration for calendars on a CalDAV server such as Nextcloud. Events can be created, **changed and deleted** from Home Assistant, including yearly ones like birthdays. The calendar stays on your server: phones, computers and Home Assistant all use the same events.

It is based on Home Assistant's own CalDAV integration, which can read and create events.

## What it does

| | Single event | Repeating event |
| --- | --- | --- |
| Create | yes | yes |
| Change title, place, note | yes | whole series |
| Change the time | yes | whole series |
| Move to another day | yes | whole series, if it repeats yearly |
| Delete | yes | whole series |
| Change or delete one occurrence | – | no, use the calendar app |

- Reminders, categories and everything else another app stored in an event are kept.
- Occurrences that were left out or changed on their own stay that way. They move along with the series; one that has a time of its own keeps it.
- If an event was changed on another device in the meantime, nothing is overwritten. Home Assistant says so, and you open the event again.
- Whatever cannot be changed safely is refused with a message (English or German).

Changes made in Home Assistant are stored on the server at once. Changes from other devices appear when a calendar view loads its events again. The state of the calendar entity is updated every 15 minutes.

## Requirements

- Home Assistant 2026.12 or newer
- A CalDAV server whose certificate Home Assistant can verify

Tested with Nextcloud 35 and Radicale 3.9.

## Installation

1. HACS → menu → **Custom repositories** → add this repository as an **Integration**, then download *Shared Calendar*. Or copy `custom_components/shared_calendar` into the `custom_components` folder of your configuration.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Shared Calendar**.

For Nextcloud:

- **URL:** `https://cloud.example.com/remote.php/dav/`
- **Username:** your Nextcloud user
- **Password:** an app password (Nextcloud → Settings → Security). It can be revoked on its own and is stored only in Home Assistant, never in a dashboard.

Every calendar of the account becomes a `calendar.*` entity. All Home Assistant users who can control these entities can change their events.

### Before you use important calendars

1. Make a calendar for testing on the server and try creating, changing and deleting there.
2. Export your important calendars (Nextcloud → Calendar → calendar menu → Export).

### Coming from the CalDAV integration

Both can run side by side, but every calendar then appears twice and the new entity gets another name, such as `calendar.birthdays_2`. To keep the entity IDs of your dashboards, remove the CalDAV integration first. CalDAV to-do lists are not part of this integration; if you use them, keep the CalDAV integration and turn off its calendar entities.

## Limits

- A calendar that is shared with you read-only still offers editing; the server then refuses the change.
- Birthdays that Nextcloud makes from your contacts cannot be changed here, only in the contacts.

## Development

```bash
pip install -r requirements-test.txt
pytest
```

The tests start a small Home Assistant and a Radicale server. `CALDAV_TEST_URL`, `CALDAV_TEST_USER` and `CALDAV_TEST_PASSWORD` run them against another **test** server.

## License

Apache License 2.0. Contains code of [Home Assistant](https://github.com/home-assistant/core) (Apache License 2.0), changed for this integration.
