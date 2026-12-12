"""Record pretalx responses for the tests: `uv run python -m tests.record`.

Always records the published schema and DemoCon's public submissions. Records reviews too if there
is a token and an event, from `pretalx login` and `use-event` or from PRETALX_TOKEN and PRETALX_EVENT. Only ever reads from pretalx. See "Recordings" in CONTRIBUTING.md.
"""

import logging
import sys

from pretalx import PretalxClient
from pretalx.api import BASE_URL
from pretalx.config import find_event, find_token, load_settings

from .recording import CALLS, PAGE_SIZE, PUBLIC_EVENT, RECORDINGS_DIR, RecordingSet, capture, scrub
from .schema import fetch_schema, save_schema

LOG = logging.getLogger(__name__)


def record(name: str, client: PretalxClient) -> None:
    """Record one set of calls, replacing its file.

    Args:
        name: The set's name in `CALLS`.
        client: The client to make the calls with.
    """
    recordings = scrub(capture(client, CALLS[name]), name.upper())
    if not any(r.query.get('page') == '2' for r in recordings):
        sys.exit(f'{client.event} has too little data to record: its lists need at least {PAGE_SIZE + 1} items.')
    RecordingSet(source='live pretalx, scrubbed', recordings=recordings).save(name)
    LOG.info('Recorded %d %s responses in %s', len(recordings), name, RECORDINGS_DIR)


def main() -> None:
    """Record everything the environment allows."""
    save_schema(fetch_schema())
    record('public', PretalxClient(PUBLIC_EVENT, page_size=PAGE_SIZE))

    settings = load_settings()
    url = settings.get('PRETALX_URL', BASE_URL)
    token, event = find_token(settings, url), find_event(settings, url)
    if token and event:
        record('private', PretalxClient(event, token, url, page_size=PAGE_SIZE))
    else:
        LOG.info('Run "pretalx login" and "pretalx use-event" to record reviews too. Their recordings are unchanged.')


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stdout)
    main()
