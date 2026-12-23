"""Pydantic models of the pretalx API responses this client uses.

pretalx leaves out fields the token's user may not see and adds new ones without a version change, so most fields are
optional and unknown ones are ignored. Linked objects are IDs unless the request expanded them.
"""

import datetime as dt
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator


# region Field types
def _pick_language(value: Any) -> Any:  # noqa: ANN401
    """Reduce a multi-language string to one language.

    Args:
        value: A plain string, or an object of strings by language code.

    Returns:
        The English string if there is one, otherwise the first non-empty one. Anything but an object is unchanged.
    """
    if isinstance(value, dict):
        return value.get('en') or next((v for v in value.values() if v), '')
    return value


type I18nStr = Annotated[str, BeforeValidator(_pick_language)]


class SubmissionState(StrEnum):
    """States a submission can be in."""

    SUBMITTED = 'submitted'
    ACCEPTED = 'accepted'
    CONFIRMED = 'confirmed'
    REJECTED = 'rejected'
    CANCELED = 'canceled'
    WITHDRAWN = 'withdrawn'
    DRAFT = 'draft'


# endregion


# region Server
class Server(BaseModel):
    """The software a pretalx server runs."""

    version: str
    # The server's current version. A token can be set to use another, which pretalx doesn't say.
    api_version: str | None = None


class AccessReport(BaseModel):
    """What can be found out about a token that pretalx accepts, and the event it's used with."""

    url: str
    version: str
    api_version: str | None
    token_source: str
    event: str | None = None  # The slug. This and the fields below are None if no event is chosen.
    event_source: str | None = None
    event_name: str | None = None  # None if the token's user can't see the event, or it doesn't exist.
    can_list_submissions: bool | None = None
    can_list_reviews: bool | None = None


# endregion


# region Events
class Event(BaseModel):
    """An event on the server. One that isn't public is only visible to its organisers and reviewers."""

    slug: str
    name: I18nStr
    is_public: bool
    date_from: dt.date
    date_to: dt.date


# endregion


# region Submissions
class Speaker(BaseModel):
    """A speaker's public profile. Email addresses are left out on purpose, so output is safer to share."""

    code: str
    name: str | None = None
    biography: str | None = None
    avatar_url: str | None = None  # None if there's no picture, or the event's CFP doesn't ask for one.


class NamedObject(BaseModel):
    """A track or submission type."""

    id: int
    name: I18nStr


class Tag(BaseModel):
    """An organiser's tag on a submission."""

    id: int
    tag: str


class Question(BaseModel):
    """A custom field on the CFP form."""

    id: int
    question: I18nStr


class Answer(BaseModel):
    """A submitter's answer to a custom field."""

    id: int
    question: Question | int
    answer: str | None = None


class Resource(BaseModel):
    """A file or link attached to a submission."""

    id: int
    resource: str | None = None
    description: str | None = None


class Submission(BaseModel):
    """A proposal submitted to the event."""

    code: str
    title: str
    state: str | None = None
    pending_state: str | None = None
    speakers: list[Speaker | str] = []
    submission_type: NamedObject | int | None = None
    track: NamedObject | int | None = None
    tags: list[Tag | int] = []
    abstract: str | None = None
    description: str | None = None
    notes: str | None = None
    internal_notes: str | None = None
    duration: int | None = None
    content_locale: str | None = None
    answers: list[Answer | int] = []
    resources: list[Resource | int] = []
    mean_score: float | None = None
    median_score: float | None = None
    created: dt.datetime | None = None


# endregion


# region Reviews
class Reviewer(BaseModel):
    """The author of a review."""

    code: str
    name: str | None = None


class ScoreCategory(BaseModel):
    """A category reviewers score submissions in."""

    id: int
    name: I18nStr
    required: bool = False
    active: bool = True


class ReviewScore(BaseModel):
    """One of the scores a reviewer can pick in a category."""

    id: int
    category: ScoreCategory | int
    value: Decimal
    label: str | None = None


class ScoreOption(BaseModel):
    """A score a reviewer can pick, with its category's details."""

    id: int
    category: ScoreCategory
    value: Decimal
    label: str | None = None


class Review(BaseModel):
    """A review of a submission.

    `user` is missing when the token's user may not see who wrote reviews. `scores` holds bare IDs in the response to
    posting a review.
    """

    id: int
    submission: Submission | str
    user: Reviewer | str | None = None
    text: str | None = None
    score: Decimal | None = None
    scores: list[ReviewScore | int] = []


# endregion
