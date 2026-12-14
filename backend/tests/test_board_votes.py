import threading
from concurrent.futures import ThreadPoolExecutor

from botocore.client import BaseClient
from conftest import (
    VOTER_A,
    VOTER_B,
    add_card,
    admin_headers,
    card_by_id,
    cast_vote,
    remove_vote,
    snapshot,
    voter_headers,
)


def make_cards(client, board_id: str, count: int) -> list[str]:
    return [
        add_card(client, board_id, f"Card {i}", voter=VOTER_B).json()["card_id"]
        for i in range(count)
    ]


def me(client, board_id: str, voter: str = VOTER_A) -> dict:
    response = client.get(f"/api/boards/{board_id}/me", headers=voter_headers(voter))
    assert response.status_code == 200, response.text
    return response.json()


def test_vote_and_unvote(client, make_board):
    board_id = make_board()["board_id"]
    [card_id] = make_cards(client, board_id, 1)

    response = cast_vote(client, board_id, card_id)
    assert response.status_code == 200
    assert response.json() == {"votes": [card_id], "votes_left": 4, "my_cards": []}
    assert card_by_id(snapshot(client, board_id), card_id)["votes"] == 1

    assert remove_vote(client, board_id, card_id).json()["votes_left"] == 5
    assert card_by_id(snapshot(client, board_id), card_id)["votes"] == 0


def test_one_vote_per_card_per_participant(client, make_board):
    board_id = make_board()["board_id"]
    [card_id] = make_cards(client, board_id, 1)
    cast_vote(client, board_id, card_id)
    again = cast_vote(client, board_id, card_id)  # idempotent, not a second vote
    assert again.status_code == 200
    assert again.json()["votes_left"] == 4
    cast_vote(client, board_id, card_id, voter=VOTER_B)
    assert card_by_id(snapshot(client, board_id), card_id)["votes"] == 2


def test_removing_a_vote_you_never_cast_is_a_no_op(client, make_board):
    board_id = make_board()["board_id"]
    [card_id] = make_cards(client, board_id, 1)
    cast_vote(client, board_id, card_id, voter=VOTER_B)
    assert remove_vote(client, board_id, card_id, voter=VOTER_A).status_code == 200
    assert card_by_id(snapshot(client, board_id), card_id)["votes"] == 1


def test_vote_limit_is_enforced_by_the_server(client, make_board):
    board_id = make_board(votes_per_participant=2)["board_id"]
    cards = make_cards(client, board_id, 3)
    assert cast_vote(client, board_id, cards[0]).status_code == 200
    assert cast_vote(client, board_id, cards[1]).json()["votes_left"] == 0

    blocked = cast_vote(client, board_id, cards[2])
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "vote_limit_reached"
    assert card_by_id(snapshot(client, board_id), cards[2])["votes"] == 0

    # Removing a vote frees it up again.
    remove_vote(client, board_id, cards[0])
    assert cast_vote(client, board_id, cards[2]).status_code == 200


def test_votes_on_deleted_cards_are_given_back(client, make_board):
    created = make_board(votes_per_participant=1)
    board_id = created["board_id"]
    first, second = make_cards(client, board_id, 2)
    cast_vote(client, board_id, first)
    assert cast_vote(client, board_id, second).status_code == 409

    client.delete(f"/api/admin/board/cards/{first}", headers=admin_headers(created["admin_token"]))
    assert me(client, board_id) == {"votes": [], "votes_left": 1, "my_cards": []}
    assert cast_vote(client, board_id, second).status_code == 200


def test_vote_on_missing_card(client, make_board):
    board_id = make_board()["board_id"]
    response = cast_vote(client, board_id, "nope1234")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "card_not_found"
    assert me(client, board_id)["votes_left"] == 5


def test_me_lists_my_cards(client, make_board):
    board_id = make_board()["board_id"]
    mine = add_card(client, board_id, voter=VOTER_A).json()["card_id"]
    add_card(client, board_id, voter=VOTER_B)
    assert me(client, board_id)["my_cards"] == [mine]
    assert me(client, board_id, VOTER_B)["my_cards"] != [mine]


def test_me_requires_voter_token(client, make_board):
    board_id = make_board()["board_id"]
    assert client.get(f"/api/boards/{board_id}/me").status_code == 422


def test_hidden_votes_until_locked(client, make_board):
    created = make_board()
    board_id = created["board_id"]
    admin = admin_headers(created["admin_token"])
    [card_id] = make_cards(client, board_id, 1)
    cast_vote(client, board_id, card_id)

    client.patch("/api/admin/board", json={"hide_votes": True}, headers=admin)
    board = snapshot(client, board_id)
    assert board["votes_hidden"] is True
    assert card_by_id(board, card_id)["votes"] is None
    # The participant still sees their own vote, and the admin sees the counts.
    assert me(client, board_id)["votes"] == [card_id]
    admin_view = client.get("/api/admin/board", headers=admin).json()
    assert card_by_id(admin_view, card_id)["votes"] == 1
    assert admin_view["votes_hidden"] is True

    # A new card doesn't leak a count either.
    assert add_card(client, board_id, "New").json()["votes"] is None

    client.post("/api/admin/board/lock", headers=admin)
    board = snapshot(client, board_id)
    assert board["votes_hidden"] is False
    assert card_by_id(board, card_id)["votes"] == 1


def test_concurrent_votes_cannot_exceed_the_limit(client, make_board, monkeypatch):
    """Two votes from one participant read the same state before either writes."""
    from flashpoll.board_store import BoardStore

    board_id = make_board(votes_per_participant=1)["board_id"]
    first, second = make_cards(client, board_id, 2)

    original = BoardStore.get_participant
    raced, interleaved = [], []

    def racing_get_participant(self, board_id_, owner):
        seen = original(self, board_id_, owner)
        if not raced:
            raced.append(True)
            # While vote 1 holds its (now stale) read, vote 2 completes.
            service = client.app.state.board_service
            interleaved.append(service.vote(board_id, second, VOTER_A, "203.0.113.7", add=True))
        return seen

    monkeypatch.setattr(BoardStore, "get_participant", racing_get_participant)
    response = cast_vote(client, board_id, first)

    assert interleaved[0].votes == [second]
    # Vote 1's write was rejected as stale, re-read, and then hit the limit.
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "vote_limit_reached"
    board = snapshot(client, board_id)
    assert sum(card["votes"] for card in board["cards"]) == 1


def test_burst_of_parallel_votes_respects_the_limit(client, make_board, monkeypatch):
    # moto isn't thread-safe. Make each DynamoDB call atomic, as it is in AWS; the race the
    # app must handle (between reading the participant and writing it) stays open.
    lock = threading.Lock()
    make_api_call = BaseClient._make_api_call

    def atomic_api_call(self, operation, params):
        with lock:
            return make_api_call(self, operation, params)

    monkeypatch.setattr(BaseClient, "_make_api_call", atomic_api_call)

    board_id = make_board(votes_per_participant=3)["board_id"]
    cards = make_cards(client, board_id, 8)

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda card_id: cast_vote(client, board_id, card_id), cards))

    statuses = sorted(response.status_code for response in responses)
    assert statuses.count(200) == 3
    assert all(status in (200, 409, 503) for status in statuses)
    board = snapshot(client, board_id)
    assert sum(card["votes"] for card in board["cards"]) == 3
    assert me(client, board_id)["votes_left"] == 0
