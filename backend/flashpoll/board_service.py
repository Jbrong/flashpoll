"""Retro board rules: lifecycle, ownership, anonymity and vote limits (docs/spec.md, section 6)."""

from collections import Counter
from dataclasses import dataclass, field
from typing import NoReturn

from . import clock
from .board_store import (
    META,
    STATE,
    BoardIdTaken,
    BoardStore,
    Limits,
    Rejected,
    Writer,
    card_sk,
)
from .config import Settings
from .errors import (
    ApiError,
    BoardClosed,
    BoardLocked,
    BoardNotFound,
    CardNotFound,
    CommentNotFound,
    LimitReached,
    NotOwner,
    Unauthorized,
    VoteLimitReached,
)
from .models import (
    AdminBoardView,
    BoardColumn,
    BoardStatus,
    BoardView,
    CardView,
    CommentView,
    CreateBoardRequest,
    CreateBoardResponse,
    CreateCardRequest,
    CreateCommentRequest,
    ParticipantView,
)
from .security import (
    hash_admin_token,
    hashes_equal,
    new_admin_token,
    new_board_id,
    new_item_id,
    scoped_hash,
)
from .service import GRACE_PERIOD_SECONDS

DAY_SECONDS = 24 * 60 * 60
CREATE_ATTEMPTS = 5
VOTE_ATTEMPTS = 5
# Time "delete board now" spends removing items before leaving the rest to TTL (Lambda
# timeout is 10 s).
DELETE_BUDGET_SECONDS = 6.0

# Anti-abuse limits (docs/spec.md, 6.2).
CARDS_PER_PARTICIPANT = 30
COMMENTS_PER_PARTICIPANT = 60
WRITES_PER_IP = 500
CARDS_PER_BOARD = 200
COMMENTS_PER_BOARD = 500

LIMITS = Limits(
    ip_writes=WRITES_PER_IP,
    board_cards=CARDS_PER_BOARD,
    board_comments=COMMENTS_PER_BOARD,
    participant_cards=CARDS_PER_PARTICIPANT,
    participant_comments=COMMENTS_PER_PARTICIPANT,
)


@dataclass
class Board:
    """One board's partition, parsed. Owner hashes stay in here and never reach a view."""

    meta: dict
    state: dict
    cards: dict[str, dict] = field(default_factory=dict)
    comments: dict[str, list[dict]] = field(default_factory=dict)
    vote_counts: Counter = field(default_factory=Counter)


class BoardService:
    def __init__(self, store: BoardStore, settings: Settings):
        self.store = store
        self.settings = settings

    # --- create -----------------------------------------------------------

    def create_board(self, request: CreateBoardRequest) -> CreateBoardResponse:
        now = clock.now()
        expires_at = now + request.expires_in_days * DAY_SECONDS
        ttl = expires_at + GRACE_PERIOD_SECONDS
        admin_token = new_admin_token()
        admin_hash = hash_admin_token(admin_token)
        columns = [{"id": f"c{i}", "name": name} for i, name in enumerate(request.columns)]
        meta = {
            "title": request.title,
            "note": request.note,
            "columns": columns,
            "admin_token_hash": admin_hash,
            "created_at": now,
            "ttl": ttl,
        }
        # Everything a participant write needs is on the small `state` item, so writes read
        # one small item instead of the board.
        state = {
            "locked": False,
            "hide_votes": False,
            "expires_at": expires_at,
            "card_count": 0,
            "comment_count": 0,
            "allow_anonymous": request.allow_anonymous,
            "votes_per_participant": request.votes_per_participant,
            "column_ids": [column["id"] for column in columns],
            "ttl": ttl,
        }
        for _ in range(CREATE_ATTEMPTS):
            board_id = new_board_id()
            try:
                self.store.create_board(
                    {**meta, "board_id": board_id}, {**state, "board_id": board_id}, admin_hash
                )
                break
            except BoardIdTaken:
                continue
        else:
            raise RuntimeError("Could not allocate a unique board id")

        return CreateBoardResponse(
            board_id=board_id,
            admin_token=admin_token,
            share_url=f"{self.settings.app_url}/b/{board_id}",
            admin_url=f"{self.settings.app_url}/b/admin#{admin_token}",
            expires_at=clock.iso(expires_at),
        )

    # --- public reads -----------------------------------------------------

    def get_board(self, board_id: str, fresh: bool = False) -> BoardView:
        """The public snapshot. It must not depend on who asks: CloudFront caches it."""
        board = self._load(board_id, consistent=fresh)
        return _view(board, admin=False)

    def get_me(self, board_id: str, voter_token: str | None) -> ParticipantView:
        state = self._load_state(board_id)
        owner = self._owner(board_id, voter_token)
        participant = self.store.get_participant(board_id, owner) or {}
        return self._participant_view(board_id, state, participant)

    # --- participant writes -----------------------------------------------

    def add_card(
        self, board_id: str, request: CreateCardRequest, voter_token: str | None, ip: str
    ) -> CardView:
        state = self._load_state(board_id)
        writer = self._writer(board_id, state, voter_token, ip)
        _require_open(state)
        if request.column_id not in state["column_ids"]:
            raise ApiError(422, "invalid_request", "That column doesn't exist")
        self._check_anonymous(state, request.anonymous)

        card = {
            "card_id": new_item_id(),
            "column_id": request.column_id,
            "text": request.text,
            "author_name": request.author_name,
            "created_at": writer.now,
        }
        try:
            self.store.add_card(writer, card, LIMITS)
        except Rejected as rejected:
            self._explain(board_id, rejected, board_full="This board is full")
        hidden = state["hide_votes"]
        return _card_view(card, [], None if hidden else 0)

    def edit_card(
        self, board_id: str, card_id: str, text: str, voter_token: str | None, ip: str
    ) -> CardView:
        state = self._load_state(board_id)
        writer = self._writer(board_id, state, voter_token, ip)
        _require_open(state)
        try:
            card = self.store.edit_card(writer, card_id, text, LIMITS)
        except Rejected as rejected:
            if "card" in rejected.parts:
                self._card_missing_or_not_owner(board_id, card_id)
            self._explain(board_id, rejected)
        # Votes and comments aren't part of an edit response; the next refresh has them.
        return _card_view(card, [], None)

    def delete_card(self, board_id: str, card_id: str, voter_token: str | None) -> None:
        state = self._load_state(board_id)
        owner = self._owner(board_id, voter_token)
        _require_open(state)
        try:
            self.store.delete_card(board_id, card_id, owner=owner, now=clock.now())
        except Rejected as rejected:
            if "card" in rejected.parts:
                self._card_missing_or_not_owner(board_id, card_id)
            self._explain(board_id, rejected)

    def add_comment(
        self,
        board_id: str,
        card_id: str,
        request: CreateCommentRequest,
        voter_token: str | None,
        ip: str,
    ) -> CommentView:
        state = self._load_state(board_id)
        writer = self._writer(board_id, state, voter_token, ip)
        _require_open(state)
        self._check_anonymous(state, request.anonymous)
        comment = {
            "comment_id": new_item_id(),
            "text": request.text,
            "author_name": request.author_name,
            "created_at": writer.now,
        }
        try:
            self.store.add_comment(writer, card_id, comment, LIMITS)
        except Rejected as rejected:
            if "card" in rejected.parts:
                raise CardNotFound() from None
            self._explain(
                board_id,
                rejected,
                board_full="This board has reached its comment limit",
                participant_full="You've reached the comment limit for this board",
            )
        return _comment_view(comment)

    def vote(
        self, board_id: str, card_id: str, voter_token: str | None, ip: str, *, add: bool
    ) -> ParticipantView:
        """Add or remove this participant's vote on a card. Idempotent.

        The limit is enforced with optimistic concurrency on the participant item, so two
        votes sent at once can't both slip under it (docs/spec.md, 6.5)."""
        state = self._load_state(board_id)
        writer = self._writer(board_id, state, voter_token, ip)
        _require_open(state)
        limit = state["votes_per_participant"]

        for _ in range(VOTE_ATTEMPTS):
            participant = self.store.get_participant(board_id, writer.owner) or {}
            votes = set(participant.get("votes", ()))
            if add:
                if card_id in votes:
                    return self._participant_view(board_id, state, participant)
                # Votes on cards deleted since are given back.
                live = self.store.existing_cards(board_id, votes)
                if len(live) >= limit:
                    raise VoteLimitReached(limit)
                new_votes = live | {card_id}
            else:
                if card_id not in votes:
                    return self._participant_view(board_id, state, participant)
                new_votes = votes - {card_id}

            try:
                self.store.set_votes(
                    writer,
                    new_votes,
                    participant.get("ver"),
                    LIMITS,
                    check_card=card_id if add else None,
                )
            except Rejected as rejected:
                if "participant" in rejected.parts and len(rejected.parts) == 1:
                    continue  # changed by a concurrent vote: re-read and re-check
                if "card" in rejected.parts:
                    raise CardNotFound() from None
                self._explain(board_id, rejected)
            return self._participant_view(board_id, state, {**participant, "votes": new_votes})
        raise ApiError(503, "busy", "Too many votes at once. Try again in a moment.")

    # --- admin ------------------------------------------------------------

    def admin_view(self, admin_token: str | None, consistent: bool = False) -> AdminBoardView:
        board_id = self._admin_board_id(admin_token)
        return _admin_view(self._load(board_id, consistent=consistent))

    def admin_set(self, admin_token: str | None, **fields) -> AdminBoardView:
        """Lock/unlock or change settings (`locked`, `hide_votes`)."""
        board_id = self._admin_board_id(admin_token)
        try:
            self.store.update_state(board_id, **fields)
        except Rejected:
            raise BoardNotFound() from None
        return self.admin_view(admin_token, consistent=True)

    def admin_delete_card(self, admin_token: str | None, card_id: str) -> None:
        board_id = self._admin_board_id(admin_token)
        try:
            self.store.delete_card(board_id, card_id, owner=None, now=clock.now())
        except Rejected as rejected:
            if "card" in rejected.parts:
                raise CardNotFound() from None
            raise BoardNotFound() from None

    def admin_delete_comment(self, admin_token: str | None, card_id: str, comment_id: str) -> None:
        board_id = self._admin_board_id(admin_token)
        try:
            self.store.delete_comment(board_id, card_id, comment_id)
        except Rejected as rejected:
            if "comment" in rejected.parts:
                raise CommentNotFound() from None
            raise BoardNotFound() from None

    def admin_delete(self, admin_token: str | None) -> None:
        board_id = self._admin_board_id(admin_token)
        self.store.delete_board(board_id, hash_admin_token(admin_token), DELETE_BUDGET_SECONDS)

    # --- helpers ----------------------------------------------------------

    def _load(self, board_id: str, consistent: bool) -> Board:
        board = _parse(self.store.board_items(board_id, consistent))
        # TTL deletion can lag, so anything past its ttl is treated as already gone.
        if board is None or board.state["ttl"] <= clock.now():
            raise BoardNotFound()
        return board

    def _load_state(self, board_id: str) -> dict:
        state = self.store.get(board_id, STATE)
        if state is None or state["ttl"] <= clock.now():
            raise BoardNotFound()
        return state

    def _admin_board_id(self, admin_token: str | None) -> str:
        if not admin_token:
            raise Unauthorized()
        admin_hash = hash_admin_token(admin_token)
        board_id = self.store.admin_target(admin_hash)
        if board_id is None:
            raise Unauthorized()
        meta = self.store.get(board_id, META)
        if meta is None or not hashes_equal(meta["admin_token_hash"], admin_hash):
            raise Unauthorized()
        if meta["ttl"] <= clock.now():
            raise Unauthorized()
        return board_id

    def _owner(self, board_id: str, voter_token: str | None) -> str:
        if not voter_token:
            raise ApiError(422, "invalid_request", "X-Voter-Token header is required")
        return scoped_hash(board_id, voter_token)

    def _writer(self, board_id: str, state: dict, voter_token: str | None, ip: str) -> Writer:
        return Writer(
            board_id=board_id,
            owner=self._owner(board_id, voter_token),
            ip_hash=scoped_hash(board_id, ip),
            now=clock.now(),
            ttl=state["ttl"],
        )

    def _check_anonymous(self, state: dict, anonymous: bool) -> None:
        if anonymous and not state["allow_anonymous"]:
            raise ApiError(422, "invalid_request", "This board needs a display name on every post")

    def _card_missing_or_not_owner(self, board_id: str, card_id: str) -> NoReturn:
        if self.store.get(board_id, card_sk(card_id)) is None:
            raise CardNotFound()
        raise NotOwner()

    def _explain(
        self,
        board_id: str,
        rejected: Rejected,
        *,
        board_full: str = "This board is full",
        participant_full: str = "You've reached the card limit for this board",
    ) -> NoReturn:
        """Turn a rejected write into the API error that explains it."""
        if "state" in rejected.parts:
            state = self._load_state(board_id)
            _require_open(state)
            raise LimitReached(board_full)
        if "participant" in rejected.parts:
            raise LimitReached(participant_full)
        if "ip" in rejected.parts:
            raise LimitReached("Too many changes from your network on this board")
        raise ApiError(409, "conflict", "That change conflicted with another one. Try again.")

    def _participant_view(self, board_id: str, state: dict, participant: dict) -> ParticipantView:
        votes = set(participant.get("votes", ()))
        live = self.store.existing_cards(board_id, votes)
        return ParticipantView(
            votes=sorted(live),
            votes_left=max(state["votes_per_participant"] - len(live), 0),
            my_cards=sorted(participant.get("cards", ())),
        )


def _status(state: dict) -> BoardStatus:
    if state["expires_at"] <= clock.now():
        return BoardStatus.closed
    return BoardStatus.locked if state["locked"] else BoardStatus.open


def _require_open(state: dict) -> None:
    status = _status(state)
    if status is BoardStatus.closed:
        raise BoardClosed()
    if status is BoardStatus.locked:
        raise BoardLocked()


def _parse(items: list[dict]) -> Board | None:
    by_sk = {item["sk"]: item for item in items}
    meta, state = by_sk.get(META), by_sk.get(STATE)
    if meta is None or state is None:
        return None
    board = Board(meta=meta, state=state)
    votes: Counter = Counter()
    for sk, item in by_sk.items():
        if sk.startswith("card#"):
            card_id, _, comment_id = sk.removeprefix("card#").partition("#cm#")
            if comment_id:
                board.comments.setdefault(card_id, []).append(item)
            else:
                board.cards[card_id] = item
        elif sk.startswith("p#"):
            votes.update(item.get("votes", ()))
    board.vote_counts = Counter({card_id: votes[card_id] for card_id in board.cards})
    return board


def _comment_view(comment: dict) -> CommentView:
    return CommentView(
        comment_id=comment["comment_id"],
        text=comment["text"],
        author=comment.get("author_name"),
        created_at=clock.iso(comment["created_at"]),
    )


def _card_view(card: dict, comments: list[dict], votes: int | None) -> CardView:
    # Only whitelisted fields leave the server: never `owner` (a participant hash).
    ordered = sorted(comments, key=lambda c: (c["created_at"], c["comment_id"]))
    return CardView(
        card_id=card["card_id"],
        column_id=card["column_id"],
        text=card["text"],
        author=card.get("author_name"),
        created_at=clock.iso(card["created_at"]),
        edited="edited_at" in card,
        votes=votes,
        comments=[_comment_view(comment) for comment in ordered],
    )


def _view(board: Board, admin: bool) -> BoardView:
    status = _status(board.state)
    votes_hidden = board.state["hide_votes"] and status is BoardStatus.open
    show_votes = admin or not votes_hidden
    cards = sorted(board.cards.values(), key=lambda c: (c["created_at"], c["card_id"]))
    return BoardView(
        board_id=board.meta["board_id"],
        title=board.meta["title"],
        note=board.meta["note"],
        columns=[BoardColumn(**column) for column in board.meta["columns"]],
        allow_anonymous=board.state["allow_anonymous"],
        votes_per_participant=board.state["votes_per_participant"],
        created_at=clock.iso(board.meta["created_at"]),
        expires_at=clock.iso(board.state["expires_at"]),
        status=status,
        votes_hidden=votes_hidden,
        cards=[
            _card_view(
                card,
                board.comments.get(card["card_id"], []),
                board.vote_counts[card["card_id"]] if show_votes else None,
            )
            for card in cards
        ],
    )


def _admin_view(board: Board) -> AdminBoardView:
    return AdminBoardView(
        **_view(board, admin=True).model_dump(),
        locked=board.state["locked"],
        hide_votes=board.state["hide_votes"],
        deletes_at=clock.iso(board.state["ttl"]),
    )
