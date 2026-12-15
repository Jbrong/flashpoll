import pytest
from conftest import (
    SETTINGS,
    VOTER_A,
    add_card,
    add_comment,
    admin_headers,
    card_by_id,
    cast_vote,
    snapshot,
)

ADMIN_ROUTES = [
    ("GET", "/api/admin/board", None),
    ("POST", "/api/admin/board/lock", None),
    ("POST", "/api/admin/board/unlock", None),
    ("PATCH", "/api/admin/board", {"hide_votes": True}),
    ("DELETE", "/api/admin/board/cards/{card_id}", None),
    ("DELETE", "/api/admin/board/cards/{card_id}/comments/{comment_id}", None),
    ("GET", "/api/admin/board/export?format=csv", None),
    ("GET", "/api/admin/board/export?format=md", None),
    ("DELETE", "/api/admin/board", None),
]


@pytest.fixture
def board(client, make_board):
    created = make_board()
    card_id = add_card(client, created["board_id"]).json()["card_id"]
    comment_id = add_comment(client, created["board_id"], card_id).json()["comment_id"]
    return {**created, "card_id": card_id, "comment_id": comment_id}


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ROUTES)
def test_admin_routes_reject_missing_or_wrong_token(client, board, make_poll, method, path, body):
    url = path.format(**board)
    poll = make_poll()
    for headers in (
        {},
        admin_headers("not-a-real-token"),
        admin_headers(board["board_id"]),  # the share link's ID is not an admin token
        admin_headers(poll["admin_token"]),  # a poll's admin token is not a board's
        {"Authorization": f"Bearer {board['admin_token']}"},
    ):
        response = client.request(method, url, json=body, headers=headers)
        assert response.status_code == 401, (headers, response.text)
        assert response.json()["error"]["code"] == "unauthorized"

    # Nothing changed.
    current = snapshot(client, board["board_id"])
    assert current["status"] == "open"
    assert card_by_id(current, board["card_id"])["comments"]


def test_board_admin_token_does_not_work_on_poll_admin(client, board):
    response = client.get("/api/admin/poll", headers=admin_headers(board["admin_token"]))
    assert response.status_code == 401


def test_admin_token_for_one_board_cannot_touch_another(client, make_board, board):
    other = make_board(title="Other")
    other_card = add_card(client, other["board_id"]).json()["card_id"]
    response = client.delete(
        f"/api/admin/board/cards/{other_card}", headers=admin_headers(board["admin_token"])
    )
    assert response.status_code == 404
    assert len(snapshot(client, other["board_id"])["cards"]) == 1


def test_admin_view(client, board):
    cast_vote(client, board["board_id"], board["card_id"])
    view = client.get("/api/admin/board", headers=admin_headers(board["admin_token"])).json()
    assert view["board_id"] == board["board_id"]
    assert view["locked"] is False
    assert view["hide_votes"] is False
    assert view["deletes_at"] == "2027-01-30T08:00:00Z"
    assert card_by_id(view, board["card_id"])["votes"] == 1


def test_lock_and_unlock_are_idempotent(client, board):
    headers = admin_headers(board["admin_token"])
    for _ in range(2):
        view = client.post("/api/admin/board/lock", headers=headers).json()
        assert (view["status"], view["locked"]) == ("locked", True)
    for _ in range(2):
        view = client.post("/api/admin/board/unlock", headers=headers).json()
        assert (view["status"], view["locked"]) == ("open", False)


def test_unlock_does_not_reopen_an_expired_board(client, board, frozen_clock):
    frozen_clock.advance(hours=14 * 24)
    view = client.post("/api/admin/board/unlock", headers=admin_headers(board["admin_token"]))
    assert view.json()["status"] == "closed"
    assert add_card(client, board["board_id"]).status_code == 409


def test_admin_can_moderate_any_card_and_comment_even_when_locked(client, board):
    headers = admin_headers(board["admin_token"])
    client.post("/api/admin/board/lock", headers=headers)

    response = client.delete(
        f"/api/admin/board/cards/{board['card_id']}/comments/{board['comment_id']}",
        headers=headers,
    )
    assert response.status_code == 204
    assert card_by_id(snapshot(client, board["board_id"]), board["card_id"])["comments"] == []
    again = client.delete(
        f"/api/admin/board/cards/{board['card_id']}/comments/{board['comment_id']}",
        headers=headers,
    )
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "comment_not_found"

    response = client.delete(f"/api/admin/board/cards/{board['card_id']}", headers=headers)
    assert response.status_code == 204
    assert snapshot(client, board["board_id"])["cards"] == []
    missing = client.delete(f"/api/admin/board/cards/{board['card_id']}", headers=headers)
    assert missing.status_code == 404


def test_moderation_frees_board_capacity(client, make_board, set_limits):
    set_limits(board_cards=1)
    created = make_board()
    card_id = add_card(client, created["board_id"]).json()["card_id"]
    assert add_card(client, created["board_id"]).status_code == 429
    client.delete(
        f"/api/admin/board/cards/{card_id}", headers=admin_headers(created["admin_token"])
    )
    assert add_card(client, created["board_id"]).status_code == 201


def test_delete_board_now(client, board, make_board, aws):
    other = make_board(title="Other")
    add_card(client, other["board_id"], voter=VOTER_A)
    cast_vote(client, board["board_id"], board["card_id"])

    response = client.delete("/api/admin/board", headers=admin_headers(board["admin_token"]))
    assert response.status_code == 204
    assert client.get(f"/api/boards/{board['board_id']}").status_code == 404
    assert add_card(client, board["board_id"]).status_code == 404
    assert (
        client.get("/api/admin/board", headers=admin_headers(board["admin_token"])).status_code
        == 401
    )

    partitions = [
        item["board_id"]["S"] for item in aws.scan(TableName=SETTINGS.boards_table)["Items"]
    ]
    pointers = [key for key in partitions if key.startswith("admin#")]
    assert len(pointers) == 1  # only the other board's admin pointer is left
    assert set(partitions) - set(pointers) == {other["board_id"]}


def test_delete_board_leaves_stragglers_to_ttl_when_out_of_time(client, board, aws, monkeypatch):
    from flashpoll import board_service

    monkeypatch.setattr(board_service, "DELETE_BUDGET_SECONDS", -1)
    response = client.delete("/api/admin/board", headers=admin_headers(board["admin_token"]))
    assert response.status_code == 204
    # Gone for every caller, even though some items still wait for TTL.
    assert client.get(f"/api/boards/{board['board_id']}").status_code == 404
    leftovers = [
        item
        for item in aws.scan(TableName=SETTINGS.boards_table)["Items"]
        if item["board_id"]["S"] == board["board_id"]
    ]
    assert leftovers
    assert all("ttl" in item for item in leftovers)


def test_poll_admin_routes_are_unchanged(client, make_poll, board):
    poll = make_poll()
    response = client.get("/api/admin/poll", headers=admin_headers(poll["admin_token"]))
    assert response.status_code == 200
    assert "cache-control" not in response.headers
