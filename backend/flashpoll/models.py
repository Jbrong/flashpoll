import re
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

MIN_EXPIRY_MINUTES = 15
MAX_EXPIRY_MINUTES = 15 * 24 * 60

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Option = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class VoteControl(StrEnum):
    open = "open"
    one_per_browser = "one_per_browser"
    one_per_ip = "one_per_ip"


class ResultsVisibility(StrEnum):
    live = "live"
    after_voting = "after_voting"
    private = "private"


class PollStatus(StrEnum):
    open = "open"
    closed = "closed"


class CreatePollRequest(BaseModel):
    question: Question
    options: list[Option] = Field(min_length=2, max_length=6)
    expires_in_minutes: int = Field(ge=MIN_EXPIRY_MINUTES, le=MAX_EXPIRY_MINUTES)
    vote_control: VoteControl = VoteControl.one_per_browser
    results_visibility: ResultsVisibility = ResultsVisibility.live

    @field_validator("options")
    @classmethod
    def options_unique(cls, options: list[str]) -> list[str]:
        if len({option.casefold() for option in options}) != len(options):
            raise ValueError("Options must be unique")
        return options


class CreatePollResponse(BaseModel):
    poll_id: str
    admin_token: str
    share_url: str
    admin_url: str
    expires_at: str


class Results(BaseModel):
    total_votes: int
    counts: list[int]


class ResultsResponse(Results):
    status: PollStatus


class PollView(BaseModel):
    poll_id: str
    question: str
    options: list[str]
    vote_control: VoteControl
    results_visibility: ResultsVisibility
    created_at: str
    expires_at: str
    status: PollStatus
    has_voted: bool
    results_available: bool


class AdminPollView(PollView):
    results: Results
    deletes_at: str


class VoteRequest(BaseModel):
    option_index: int = Field(ge=0)


class VoteResponse(BaseModel):
    results: Results | None


# --- retro boards (docs/spec.md, section 6) ---------------------------------

BOARD_EXPIRY_DAYS = (7, 14, 30)
DEFAULT_COLUMNS = ["Keep", "Change", "Try Next Time", "Needs"]
# Newlines are allowed in cards and comments; other control characters are not.
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _plain_text(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    if CONTROL_CHARS.search(value):
        raise ValueError("Text can't contain control characters")
    return value


def _single_line(value: str) -> str:
    if CONTROL_CHARS.search(value) or "\n" in value or "\r" in value:
        raise ValueError("Must be a single line of text")
    return value


Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(_single_line),
]
Note = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=1000), AfterValidator(_plain_text)
]
ColumnName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=40),
    AfterValidator(_single_line),
]
DisplayName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=40),
    AfterValidator(_single_line),
]
CardText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=280),
    AfterValidator(_plain_text),
]


class BoardStatus(StrEnum):
    open = "open"
    locked = "locked"
    closed = "closed"


class CreateBoardRequest(BaseModel):
    title: Title
    note: Note = ""
    columns: list[ColumnName] = Field(
        default_factory=lambda: list(DEFAULT_COLUMNS), min_length=2, max_length=6
    )
    allow_anonymous: bool = True
    votes_per_participant: int = Field(default=5, ge=1, le=10)
    expires_in_days: Literal[7, 14, 30] = 14

    @field_validator("columns")
    @classmethod
    def columns_unique(cls, columns: list[str]) -> list[str]:
        if len({column.casefold() for column in columns}) != len(columns):
            raise ValueError("Column names must be unique")
        return columns


class CreateBoardResponse(BaseModel):
    board_id: str
    admin_token: str
    share_url: str
    admin_url: str
    expires_at: str


class Authored(BaseModel):
    """Who wrote a card or comment. `author_name` is ignored when `anonymous` is true."""

    author_name: DisplayName | None = None
    anonymous: bool = False

    @model_validator(mode="after")
    def name_unless_anonymous(self):
        if self.anonymous:
            self.author_name = None
        elif not self.author_name:
            raise ValueError("Enter a display name, or post anonymously")
        return self


class CreateCardRequest(Authored):
    column_id: str = Field(min_length=1, max_length=8)
    text: CardText


class EditCardRequest(BaseModel):
    text: CardText


class CreateCommentRequest(Authored):
    text: CardText


class BoardColumn(BaseModel):
    id: str
    name: str


class CommentView(BaseModel):
    comment_id: str
    text: str
    author: str | None  # None = Anonymous
    created_at: str


class CardView(BaseModel):
    card_id: str
    column_id: str
    text: str
    author: str | None  # None = Anonymous
    created_at: str
    edited: bool
    votes: int | None  # None while votes are hidden
    comments: list[CommentView]


class BoardView(BaseModel):
    board_id: str
    title: str
    note: str
    columns: list[BoardColumn]
    allow_anonymous: bool
    votes_per_participant: int
    created_at: str
    expires_at: str
    status: BoardStatus
    votes_hidden: bool
    cards: list[CardView]


class AdminBoardView(BoardView):
    locked: bool
    hide_votes: bool
    deletes_at: str


class ParticipantView(BaseModel):
    votes: list[str]
    votes_left: int
    my_cards: list[str]


class BoardSettingsRequest(BaseModel):
    hide_votes: bool
