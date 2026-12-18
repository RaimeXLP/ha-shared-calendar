"""Fixtures: a real calendar server and Home Assistant connected to it.

By default a throwaway Radicale server is started. CALDAV_TEST_URL,
CALDAV_TEST_USER and CALDAV_TEST_PASSWORD use another test server, such as a
local Nextcloud. Every test makes its own calendar and deletes only that one.
"""

import os
import socket
import subprocess
import sys
import time
import urllib.request

# Home Assistant replaces httpx and has to come before the CalDAV library
import homeassistant.const  # noqa: F401  # isort: skip

from collections.abc import AsyncGenerator, Generator
from pathlib import Path
from typing import NamedTuple
from uuid import uuid4

import pytest
from caldav.collection import Calendar
from caldav.davclient import DAVClient
from homeassistant import loader
from homeassistant.auth import auth_manager_from_config
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.shared_calendar.const import DOMAIN

ROOT = Path(__file__).parent.parent


def free_port() -> int:
    """Return a port that nothing listens on."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Server(NamedTuple):
    """Where the calendar server is."""

    url: str
    username: str
    password: str


@pytest.fixture(scope="session")
def server(tmp_path_factory: pytest.TempPathFactory) -> Generator[Server]:
    """Return a running calendar server."""
    if url := os.environ.get("CALDAV_TEST_URL"):
        yield Server(
            url, os.environ["CALDAV_TEST_USER"], os.environ["CALDAV_TEST_PASSWORD"]
        )
        return
    folder: Path = tmp_path_factory.mktemp("radicale")
    port = free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "radicale",
            "--config=",
            f"--server-hosts=127.0.0.1:{port}",
            "--auth-type=none",
            f"--storage-filesystem-folder={folder}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        url = f"http://127.0.0.1:{port}/"
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        yield Server(url, "tester", "tester")
    finally:
        process.terminate()
        process.wait()


@pytest.fixture(scope="session")
def test_calendar(server: Server) -> Generator[Calendar]:
    """Make one calendar for all tests, as Nextcloud limits how many are made."""
    client = DAVClient(server.url, username=server.username, password=server.password)
    cal_id = f"test-{uuid4().hex[:8]}"
    calendar = client.get_principal().make_calendar(name=cal_id, cal_id=cal_id)
    yield calendar
    calendar.delete()


@pytest.fixture
def calendar(test_calendar: Calendar) -> Generator[Calendar]:
    """Return the empty calendar, seen as from another device."""
    yield test_calendar
    for event in test_calendar.get_events():
        event.delete()


@pytest.fixture
async def hass(tmp_path: Path) -> AsyncGenerator[HomeAssistant]:
    """Return a small Home Assistant with its API on a port of its own."""
    (tmp_path / "custom_components").symlink_to(ROOT / "custom_components")
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = ConfigEntries(hass, {})
    assert await async_load_base_functionality(hass)
    hass.auth = await auth_manager_from_config(hass, [{"type": "homeassistant"}], [])
    await hass.config.async_set_time_zone("Europe/Berlin")
    config = {"http": {"server_host": "127.0.0.1", "server_port": free_port()}}
    for domain in ("homeassistant", "http", "api", "websocket_api", "calendar"):
        assert await async_setup_component(hass, domain, config), domain
    await hass.async_start()
    yield hass
    await hass.async_stop(force=True)


@pytest.fixture
async def entity_id(hass: HomeAssistant, calendar: Calendar, server: Server) -> str:
    """Set up the integration like a user and return the new calendar's entity."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "url": server.url,
            "username": server.username,
            "password": server.password,
            "verify_ssl": True,
        },
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    name = await hass.async_add_executor_job(calendar.get_display_name)
    return f"calendar.{name.lower().replace('-', '_')}"
