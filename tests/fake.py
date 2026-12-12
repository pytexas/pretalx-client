"""A fake pretalx for tests: a localhost HTTP server that plays back recorded responses.

Point a real `PretalxClient` at `url`. A request with no recording gets a 501 and is listed in `unrecorded`, which the
`fake` fixture turns into a test failure.
"""

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Self
from urllib.parse import parse_qs, urlsplit

from .recording import Recording, RecordingSet, generalize_path


@dataclass(frozen=True)
class Request:
    """A request the fake received."""

    method: str
    event: str | None
    path: str
    query: dict[str, list[str]]
    authorization: str | None
    body: Any


@dataclass(frozen=True)
class Answer:
    """A response a test wants instead of a recorded one."""

    status: int
    body: Any
    headers: dict[str, str]


class FakePretalx:
    """Serves every recording, whatever the event, and logs the requests it gets."""

    def __init__(self) -> None:
        """Start the server."""
        self.requests: list[Request] = []
        self.unrecorded: list[Request] = []
        self._answers: list[Answer] = []
        self._recordings = [r for name in ('public', 'private', 'posted') for r in RecordingSet.load(name).recordings]

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), self._handler())
        self.url = f'http://127.0.0.1:{self._server.server_port}'
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self._thread.start()

    def __enter__(self) -> Self:
        """Use the server as a context manager."""
        return self

    def __exit__(self, *_: object) -> None:
        """Stop the server."""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def answer_next(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:  # noqa: ANN401
        """Queue a response to give, once, before going back to the recordings.

        Args:
            status: HTTP status.
            body: The JSON body.
            headers: Extra headers.
        """
        self._answers.append(Answer(status, body, headers or {}))

    def _find(self, request: Request) -> Recording | None:
        """Find the recording of a request. The page size may differ, since the recorder uses a tiny one.

        Returns:
            The recording, or None if the request was never recorded.
        """

        def drop_page_size(query: dict[str, Any]) -> dict[str, Any]:
            return {k: v for k, v in query.items() if k != 'page_size'}

        query = drop_page_size({k: ','.join(v) for k, v in request.query.items()})
        for recording in self._recordings:
            if (recording.method, recording.path, drop_page_size(recording.query)) == (
                request.method,
                request.path,
                query,
            ):
                return recording
        return None

    def _respond(self, request: Request) -> Answer:
        """Choose the response to a request."""
        self.requests.append(request)
        if self._answers:
            return self._answers.pop(0)
        if recording := self._find(request):
            return Answer(recording.status, recording.body, {})
        self.unrecorded.append(request)
        return Answer(501, {'detail': 'Not recorded.'}, {})

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        """Build a request handler class bound to this server."""
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                url = urlsplit(self.path)
                answer = fake._respond(
                    Request(
                        method=self.command,
                        event=url.path.removeprefix('/api/events/').partition('/')[0] or None,
                        path=generalize_path(url.path),
                        query=parse_qs(url.query),
                        authorization=self.headers.get('Authorization'),
                        body=json.loads(raw) if raw else None,
                    )
                )
                content = json.dumps(answer.body).encode()
                self.send_response(answer.status)
                for name, value in {'Content-Type': 'application/json', **answer.headers}.items():
                    self.send_header(name, value)
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            do_GET = _serve  # noqa: N815
            do_POST = _serve  # noqa: N815

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                """Keep the test output quiet."""

        return Handler
