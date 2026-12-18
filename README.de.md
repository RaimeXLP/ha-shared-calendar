# Shared Calendar

*[English](README.md)*

Eine Home-Assistant-Integration für Kalender auf einem CalDAV-Server wie Nextcloud. Termine lassen sich in Home Assistant anlegen, **ändern und löschen**, auch jährliche wie Geburtstage. Der Kalender bleibt auf eurem Server: Handys, Computer und Home Assistant nutzen dieselben Termine.

Grundlage ist die CalDAV-Integration von Home Assistant, die Termine lesen und anlegen kann.

## Was geht

| | Einzelner Termin | Wiederkehrender Termin |
| --- | --- | --- |
| Anlegen | ja | ja |
| Titel, Ort, Notiz ändern | ja | ganze Serie |
| Uhrzeit ändern | ja | ganze Serie |
| Auf einen anderen Tag verschieben | ja | ganze Serie, wenn sie jährlich ist |
| Löschen | ja | ganze Serie |
| Nur ein Vorkommen ändern oder löschen | – | nein, dafür die Kalender-App nutzen |

- Erinnerungen, Kategorien und alles andere, was eine App im Termin gespeichert hat, bleiben erhalten.
- Ausgelassene oder einzeln geänderte Vorkommen bleiben so. Sie wandern mit der Serie mit; hat eines eine eigene Uhrzeit, behält es sie.
- Wurde ein Termin inzwischen auf einem anderen Gerät geändert, wird nichts überschrieben. Home Assistant meldet das, und ihr öffnet den Termin neu.
- Was sich nicht sicher ändern lässt, wird mit einer Meldung abgelehnt (deutsch oder englisch).

Änderungen aus Home Assistant stehen sofort auf dem Server. Änderungen anderer Geräte erscheinen, sobald eine Kalenderansicht ihre Termine neu lädt. Der Zustand der Kalender-Entität wird alle 15 Minuten aktualisiert.

## Voraussetzungen

- Home Assistant 2026.12 oder neuer
- Ein CalDAV-Server, dessen Zertifikat Home Assistant prüfen kann

Getestet mit Nextcloud 35 und Radicale 3.9.

## Installation

1. HACS → Menü → **Benutzerdefinierte Repositories** → dieses Repository als **Integration** hinzufügen, dann *Shared Calendar* herunterladen. Oder `custom_components/shared_calendar` in den Ordner `custom_components` der Konfiguration kopieren.
2. Home Assistant neu starten.
3. **Einstellungen → Geräte & Dienste → Integration hinzufügen → Shared Calendar**.

Für Nextcloud:

- **URL:** `https://cloud.example.com/remote.php/dav/`
- **Benutzername:** euer Nextcloud-Benutzer
- **Passwort:** ein App-Passwort (Nextcloud → Einstellungen → Sicherheit). Es lässt sich einzeln widerrufen und liegt nur in Home Assistant, nie in einem Dashboard.

Jeder Kalender des Kontos wird zu einer `calendar.*`-Entität. Alle Home-Assistant-Benutzer, die diese Entitäten steuern dürfen, können die Termine ändern.

### Bevor wichtige Kalender dran sind

1. Auf dem Server einen Testkalender anlegen und dort Anlegen, Ändern und Löschen ausprobieren.
2. Die wichtigen Kalender exportieren (Nextcloud → Kalender → Kalendermenü → Exportieren).

### Umstieg von der CalDAV-Integration

Beide können nebeneinander laufen, dann erscheint aber jeder Kalender doppelt, und die neue Entität heißt anders, etwa `calendar.geburtstage_2`. Damit die Entitäts-IDs eurer Dashboards bleiben, zuerst die CalDAV-Integration entfernen. CalDAV-Aufgabenlisten gehören nicht zu dieser Integration; wer sie nutzt, behält die CalDAV-Integration und schaltet dort die Kalender-Entitäten aus.

## Grenzen

- Auch ein nur zum Lesen geteilter Kalender bietet das Bearbeiten an; der Server lehnt die Änderung dann ab.
- Geburtstage, die Nextcloud aus den Kontakten erzeugt, lassen sich nicht hier ändern, nur in den Kontakten.

## Entwicklung

```bash
pip install -r requirements-test.txt
pytest
```

Die Tests starten ein kleines Home Assistant und einen Radicale-Server. Mit `CALDAV_TEST_URL`, `CALDAV_TEST_USER` und `CALDAV_TEST_PASSWORD` laufen sie gegen einen anderen **Test**-Server.

## Lizenz

Apache License 2.0. Enthält Code von [Home Assistant](https://github.com/home-assistant/core) (Apache License 2.0), für diese Integration geändert.
