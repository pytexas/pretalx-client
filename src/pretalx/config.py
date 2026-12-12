"""Settings from environment variables and `.env` files, and what `pretalx login` and `use-event` save."""

import json
import os

import keyring
from dotenv import dotenv_values, find_dotenv
from keyring.errors import NoKeyringError
from platformdirs import user_state_path

PREFIX = 'PRETALX_'
KEYRING_SERVICE = 'pretalx-cli'
STATE_PATH = user_state_path('pretalx-cli', appauthor=False) / 'state.json'


# region Settings


def load_settings() -> dict[str, str]:
    """Read the `PRETALX_*` settings.

    They come from the nearest `.env` file in the current directory or its parents, and from environment variables,
    which win. The file's values aren't added to the environment, so other programs this one starts don't get the token.

    Returns:
        The settings that aren't empty, by variable name.
    """
    path = find_dotenv(usecwd=True)
    sources = (dotenv_values(path) if path else {}, os.environ)
    return {k: v for source in sources for k, v in source.items() if k.startswith(PREFIX) and v}


# endregion


# region Tokens
# Tokens and events are stored by server address, so a token is never sent to a server it wasn't saved for.
def _name_account(base_url: str) -> str:
    """Name the entry for a server."""
    return base_url.rstrip('/').lower()


def find_token(settings: dict[str, str], base_url: str) -> str | None:
    """Find the API token for a server.

    Args:
        settings: The settings, whose `PRETALX_TOKEN` wins over a saved token.
        base_url: The server's address.

    Returns:
        The token, or None if there isn't one, or the system has no credential manager.
    """
    if token := settings.get('PRETALX_TOKEN'):
        return token
    try:
        return keyring.get_password(KEYRING_SERVICE, _name_account(base_url))
    except NoKeyringError:
        return None


def save_token(base_url: str, token: str) -> None:
    """Save a server's API token in the OS credential manager, replacing any earlier one.

    Args:
        base_url: The server's address.
        token: The token.
    """
    keyring.set_password(KEYRING_SERVICE, _name_account(base_url), token)


def delete_token(base_url: str) -> bool:
    """Delete a server's API token from the OS credential manager.

    Args:
        base_url: The server's address.

    Returns:
        Whether there was one to delete.
    """
    if keyring.get_password(KEYRING_SERVICE, _name_account(base_url)) is None:
        return False
    keyring.delete_password(KEYRING_SERVICE, _name_account(base_url))
    return True


# endregion


# region Current event
def _load_events() -> dict[str, str]:
    """Load the saved events' slugs, by server. A missing or damaged file counts as empty."""
    try:
        return dict(json.loads(STATE_PATH.read_text(encoding='utf-8'))['events'])
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return {}


def _save_events(events: dict[str, str]) -> None:
    """Save the events' slugs, by server, or delete the file if there are none."""
    if events:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps({'events': events}, indent=2) + '\n', encoding='utf-8')
    else:
        STATE_PATH.unlink(missing_ok=True)


def find_event(settings: dict[str, str], base_url: str) -> str | None:
    """Find the event to use on a server.

    Args:
        settings: The settings, whose `PRETALX_EVENT` wins over the saved event.
        base_url: The server's address.

    Returns:
        The event's slug, or None if there isn't one.
    """
    return settings.get('PRETALX_EVENT') or _load_events().get(_name_account(base_url))


def save_event(base_url: str, slug: str) -> None:
    """Save the event to use on a server.

    Args:
        base_url: The server's address.
        slug: The event's slug.
    """
    _save_events(_load_events() | {_name_account(base_url): slug})


def delete_event(base_url: str) -> bool:
    """Forget the event to use on a server.

    Args:
        base_url: The server's address.

    Returns:
        Whether there was one to forget.
    """
    events = _load_events()
    if events.pop(_name_account(base_url), None) is None:
        return False
    _save_events(events)
    return True


# endregion
