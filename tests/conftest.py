"""Pytest configuration and shared fixtures."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import keyring
import pytest
import urllib3.util.connection
from keyring.backend import KeyringBackend

from pretalx import PretalxClient
from pretalx.api import BASE_URL
from pretalx.config import find_event, find_token, load_settings

from .fake import FakePretalx

TOKEN = 'test-token'  # noqa: S105


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add the --run-live option."""
    parser.addoption('--run-live', action='store_true', help='Compare live pretalx with the recorded responses.')


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip live tests unless --run-live is given, and tests that need a token when there isn't one."""
    run_live = config.getoption('--run-live')
    # Only live runs look for a token, since doing so can make the OS ask for permission.
    has_token = False
    if run_live:
        settings = load_settings()
        url = settings.get('PRETALX_URL', BASE_URL)
        has_token = bool(find_event(settings, url) and find_token(settings, url))
    for item in items:
        if 'live' in item.keywords and not run_live:
            item.add_marker(pytest.mark.skip(reason='uses live pretalx; pass --run-live to run'))
        elif 'needs_token' in item.keywords and not has_token:
            item.add_marker(pytest.mark.skip(reason='run "pretalx login" and "pretalx use-event" to run'))


@pytest.fixture(autouse=True)
def offline(request, monkeypatch) -> None:
    """Refuse connections to anything but localhost, except in tests marked live."""
    if request.node.get_closest_marker('live'):
        return
    connect = urllib3.util.connection.create_connection

    def local_only(address: tuple[str, int], *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        if address[0] != '127.0.0.1':
            msg = f'Offline test tried to connect to {address[0]}'
            raise RuntimeError(msg)
        return connect(address, *args, **kwargs)

    monkeypatch.setattr(urllib3.util.connection, 'create_connection', local_only)


class MemoryKeyring(KeyringBackend):
    """A credential manager that forgets everything after the test."""

    priority = 0.1  # Below every real one, so that keyring never picks it by itself.

    def __init__(self) -> None:
        """Start empty."""
        super().__init__()
        self.passwords: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        """Get a saved password."""
        return self.passwords.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        """Save a password."""
        self.passwords[service, username] = password

    def delete_password(self, service: str, username: str) -> None:
        """Delete a saved password."""
        del self.passwords[service, username]


@pytest.fixture(autouse=True)
def memory_keyring(request) -> Iterator[MemoryKeyring | None]:
    """Keep every test away from the developer's credential manager, except those marked live."""
    if request.node.get_closest_marker('live'):
        yield None
        return
    original = keyring.get_keyring()
    memory = MemoryKeyring()
    keyring.set_keyring(memory)
    yield memory
    keyring.set_keyring(original)


@pytest.fixture(autouse=True)
def state_path(request, monkeypatch, tmp_path) -> Path | None:
    """Keep every test away from the developer's saved event, except those marked live."""
    if request.node.get_closest_marker('live'):
        return None
    path = tmp_path / 'state' / 'state.json'
    monkeypatch.setattr('pretalx.config.STATE_PATH', path)
    return path


@pytest.fixture
def fake() -> Iterator[FakePretalx]:
    """A fake pretalx playing back the recordings. The test fails if it gets a request that isn't recorded."""
    with FakePretalx() as fake:
        yield fake
    if fake.unrecorded:
        requests = '\n'.join(map(str, fake.unrecorded))
        pytest.fail(f'Requests with no recording (add them to CALLS in tests/recording.py and re-record):\n{requests}')


@pytest.fixture
def client(fake) -> Iterator[PretalxClient]:
    """A client for the fake."""
    client = PretalxClient('testconf', TOKEN, fake.url)
    with client.session:
        yield client


@pytest.fixture
def no_settings(monkeypatch, tmp_path) -> None:
    """No settings, whatever the developer has in their environment or `.env`."""
    monkeypatch.chdir(tmp_path)
    for name in ('PRETALX_URL', 'PRETALX_EVENT', 'PRETALX_TOKEN'):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def cli_env(fake, no_settings, monkeypatch) -> None:
    """Environment variables that point the command line at the fake."""
    monkeypatch.setenv('PRETALX_URL', fake.url)
    monkeypatch.setenv('PRETALX_EVENT', 'testconf')
    monkeypatch.setenv('PRETALX_TOKEN', TOKEN)
