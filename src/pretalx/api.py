"""pretalx API client."""

import logging
import time
from collections.abc import Iterable, Iterator
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from typing import Any
from urllib.parse import quote

from requests import PreparedRequest, Response, Session
from requests.auth import AuthBase

from .models import Event, Review, ReviewScore, ScoreOption, Server, Submission, SubmissionState

LOG = logging.getLogger(__name__)

# region Constants
BASE_URL = 'https://pretalx.com'
MAX_RETRIES = 3
DEFAULT_RETRY_AFTER = 5  # seconds to wait when a 429 doesn't say

SUBMISSION_EXPAND = ('speakers', 'submission_type', 'track', 'tags')
SUBMISSION_DETAIL_EXPAND = (*SUBMISSION_EXPAND, 'answers.question', 'resources')

SCORE_ID_HELP = (
    "pretalx's API has no list of scores, so they can only be read from existing reviews. To use one that isn't in any "
    "review yet, pass its ID: in the web review form, it's the value of the score's radio button."
)
# endregion


# region Exceptions
class PretalxError(RuntimeError):
    """Base for this client's errors."""


class ApiError(PretalxError):
    """pretalx answered with an error."""

    def __init__(self, status_code: int, detail: str) -> None:
        """Create the error.

        Args:
            status_code: The response's HTTP status.
            detail: What pretalx said was wrong.
        """
        super().__init__(f'pretalx returned {status_code}: {detail}')
        self.status_code = status_code
        self.detail = detail


class ScoreError(PretalxError):
    """A score couldn't be matched to one pretalx knows."""


# endregion


# region Helpers
class TokenAuth(AuthBase):
    """Authenticate with a pretalx API token.

    An auth object rather than a session header, because requests replaces a plain Authorization header with
    credentials from `~/.netrc` when there are any for the host.
    """

    def __init__(self, token: str) -> None:
        """Create the auth.

        Args:
            token: The API token.
        """
        self._token = token

    def __call__(self, r: PreparedRequest) -> PreparedRequest:
        """Add the token to a request."""
        r.headers['Authorization'] = f'Token {self._token}'
        return r


def _describe_error(response: Response) -> str:
    """Read the reason from an error response.

    Args:
        response: The error response.

    Returns:
        The `detail` message, the per-field messages joined together, or the HTTP reason if the body is neither.
    """
    try:
        body = response.json()
    except ValueError:
        return response.reason

    match body:
        case {'detail': detail}:
            return str(detail)
        case dict():
            return '; '.join(
                f'{field}: {" ".join(map(str, messages)) if isinstance(messages, list) else messages}'
                for field, messages in body.items()
            )
        case _:
            return str(body)


def _matches_value(score: ScoreOption, wanted: str) -> bool:
    """Check whether a score has the given value or label.

    Args:
        score: The score to check.
        wanted: A number, or a label in any case.

    Returns:
        Whether it matches.
    """
    if score.label and score.label.casefold() == wanted.casefold():
        return True
    try:
        return score.value == Decimal(wanted)
    except InvalidOperation:
        return False


# endregion


# region Client
class PretalxClient:
    """Client for a pretalx server's events, and one event's submissions and reviews."""

    def __init__(
        self,
        event: str | None = None,
        token: str | None = None,
        base_url: str = BASE_URL,
        timeout: float = 30,
        page_size: int | None = None,
    ) -> None:
        """Create a client.

        Args:
            event: The event's slug, such as `pytexas-2027`. Only listing and getting events work without one.
            token: API token, from the `/orga/me` page. Without one, only submissions on a public schedule are visible.
            base_url: Address of the pretalx server, without `/api`.
            timeout: Seconds to wait for the server before giving up on a request.
            page_size: Items to request per page of a list. None leaves it to the server, which also sets the maximum.
        """
        self.event = event
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.page_size = page_size
        self.session = Session()
        if token:
            self.session.auth = TokenAuth(token)
        self.session.headers['Accept'] = 'application/json'

    def _event_path(self, path: str) -> str:
        """Build a path under the client's event.

        Args:
            path: Path under the event, such as `reviews/`.

        Returns:
            The path under `/api/`.

        Raises:
            PretalxError: The client has no event.
        """
        if not self.event:
            msg = 'This needs an event.'
            raise PretalxError(msg)
        return f'events/{quote(self.event, safe="")}/{path}'

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:  # noqa: ANN401
        """Make a request, waiting and retrying when rate limited.

        Args:
            method: HTTP method.
            path: Path under `/api/`, such as `events/`.
            params: Query parameters. Those that are None are left out.
            json: JSON body.

        Returns:
            The decoded JSON response.

        Raises:
            ApiError: pretalx answered with an error, or was still rate limiting after the last retry.
        """
        url = f'{self.base_url}/api/{path}'

        for retries_left in range(MAX_RETRIES, -1, -1):
            response = self.session.request(method, url, params=params, json=json, timeout=self.timeout)
            LOG.debug('%s %s: %d', method, response.url, response.status_code)
            if response.status_code != HTTPStatus.TOO_MANY_REQUESTS or not retries_left:
                break

            retry_after = response.headers.get('Retry-After', '')
            wait = int(retry_after) if retry_after.isdecimal() else DEFAULT_RETRY_AFTER
            LOG.warning('Rate limited by pretalx. Retrying in %d seconds.', wait)
            time.sleep(wait)

        if not response.ok:
            raise ApiError(response.status_code, _describe_error(response))
        return response.json()

    def _list(self, path: str, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
        """Get every item of a paginated list, requesting pages as they're needed.

        Args:
            path: Path under the event.
            params: Query parameters.

        Yields:
            Each item.
        """
        # Pages are counted here instead of following the response's `next` URL, so the token only goes to `base_url`.
        page = 1
        while True:
            data = self._request(
                'GET', self._event_path(path), params={**params, 'page': page, 'page_size': self.page_size}
            )
            yield from data['results']
            if not data['next']:
                return
            page += 1

    def get_server(self) -> Server:
        """Get the server's versions.

        Notes:
            This needs no token, but pretalx answers 401 if there is one and it's not valid.

        Returns:
            The versions.
        """
        return Server.model_validate(self._request('GET', ''))

    def list_events(self, search: str | None = None) -> list[Event]:
        """List the events the token's user can see.

        Notes:
            That's every public event on the server, plus the private ones the user works on. pretalx doesn't say
            which public events are the user's.

        Args:
            search: Only events whose name contains this.

        Returns:
            The events, latest first.
        """
        return [Event.model_validate(item) for item in self._request('GET', 'events/', params={'q': search})]

    def get_event(self) -> Event:
        """Get the client's event.

        Returns:
            The event.
        """
        return Event.model_validate(self._request('GET', self._event_path('')))

    def list_submissions(
        self,
        states: Iterable[SubmissionState] = (),
        track: int | None = None,
        submission_type: int | None = None,
        search: str | None = None,
    ) -> Iterator[Submission]:
        """List submissions, with their speakers, type, track and tags.

        Args:
            states: Only submissions in one of these states. Empty for any state.
            track: Only submissions in the track with this ID.
            submission_type: Only submissions of the type with this ID.
            search: Only submissions whose title or speaker names contain this.

        Yields:
            Each submission, by code.
        """
        params = {
            'state': [str(s) for s in states],
            'track': track,
            'submission_type': submission_type,
            'q': search,
            'expand': ','.join(SUBMISSION_EXPAND),
        }
        for item in self._list('submissions/', params):
            yield Submission.model_validate(item)

    def get_submission(self, code: str) -> Submission:
        """Get a submission, with its speakers, custom field answers and resources.

        Args:
            code: The submission's code, in any case.

        Returns:
            The submission.
        """
        params = {'expand': ','.join(SUBMISSION_DETAIL_EXPAND)}
        return Submission.model_validate(
            self._request('GET', self._event_path(f'submissions/{quote(code, safe="")}/'), params=params),
        )

    def list_reviews(
        self,
        submission: str | None = None,
        user: str | None = None,
        states: Iterable[SubmissionState] = (),
        track: int | None = None,
        search: str | None = None,
    ) -> Iterator[Review]:
        """List reviews, with their submission, reviewer and score categories.

        Args:
            submission: Only reviews of the submission with this code.
            user: Only reviews by the reviewer with this code.
            states: Only reviews of submissions in one of these states. Empty for any state.
            track: Only reviews of submissions in the track with this ID.
            search: Only reviews whose submission title or reviewer name contains this.

        Yields:
            Each review, oldest first.
        """
        params = {
            # Unlike the submission detail URL, this filter only matches the exact, uppercase code.
            'submission': submission.upper() if submission else None,
            'user': user,
            'submission__state': [str(s) for s in states],
            'submission__track': track,
            'q': search,
            'expand': 'user,submission,scores.category',
        }
        for item in self._list('reviews/', params):
            yield Review.model_validate(item)

    def find_scores(self) -> list[ScoreOption]:
        """Find the scores reviewers can pick, by reading every existing review.

        Notes:
            The API has no endpoint for scores, so one that no review has used yet is missing.

        Returns:
            The scores found, ordered by category and then value.

        Raises:
            ScoreError: The token's user may not list reviews.
            ApiError: pretalx answered with any other error.
        """
        options: dict[int, ScoreOption] = {}
        try:
            for review in self.list_reviews():
                for score in review.scores:
                    if isinstance(score, ReviewScore) and score.id not in options:
                        options[score.id] = ScoreOption.model_validate(score.model_dump())
        except ApiError as e:
            if e.status_code != HTTPStatus.FORBIDDEN:
                raise
            msg = f"You aren't allowed to list this event's reviews ({e.detail}) {SCORE_ID_HELP}"
            raise ScoreError(msg) from e
        return sorted(options.values(), key=lambda s: (s.category.id, s.value))

    def resolve_scores(self, specs: Iterable[str]) -> list[int]:
        """Turn scores written by a person into the IDs `create_review` needs.

        Args:
            specs: Each a score's ID, or `category=score` with the score's value or label, such as `Relevance=3`.

        Returns:
            The score IDs, in the same order.

        Raises:
            ScoreError: A spec is neither an ID nor `category=score`.
            ScoreError: A spec doesn't match exactly one score found in existing reviews.
        """
        ids = []
        known: list[ScoreOption] | None = None
        for spec in specs:
            if spec.isdecimal():
                ids.append(int(spec))
                continue

            category, separator, value = (part.strip() for part in spec.partition('='))
            if not (category and separator and value):
                msg = f'{spec!r} is not a score ID or CATEGORY=SCORE.'
                raise ScoreError(msg)

            if known is None:
                known = self.find_scores()
            matches = [
                s.id for s in known if s.category.name.casefold() == category.casefold() and _matches_value(s, value)
            ]
            if len(matches) != 1:
                msg = f'{spec!r} matches {len(matches)} of the scores used in existing reviews. {SCORE_ID_HELP}'
                raise ScoreError(msg)
            ids.append(matches[0])
        return ids

    def create_review(self, submission: str, text: str | None = None, scores: Iterable[int] = ()) -> Review:
        """Post a review as the token's user.

        Args:
            submission: Code of the submission to review.
            text: The review's text, as Markdown.
            scores: IDs of the picked scores, at most one per category.

        Returns:
            The new review.
        """
        payload: dict[str, Any] = {'submission': submission.upper()}
        if text:
            payload['text'] = text
        # pretalx rejects an empty list even for events where scores are optional.
        if score_ids := list(scores):
            payload['scores'] = score_ids
        return Review.model_validate(self._request('POST', self._event_path('reviews/'), json=payload))


# endregion
