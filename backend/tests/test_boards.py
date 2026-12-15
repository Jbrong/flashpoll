import pytest
from conftest import (
    SETTINGS,
    START,
    VOTER_A,
    VOTER_B,
    add_card,
    add_comment,
    admin_headers,
    card_by_id,
    snapshot,
    voter_headers,
)

DAY = 24 * 60 * 60

# --- create ---------------------------------------------------------------------------------


def test_create_board_with_defaults(client, make_board, aws):
    created = make_board()
    board_id = created["board_id"]
    assert len(board_id) == 12
    assert created["share_url"] == f"https://flashpoll.test/b/{board_id}"
    assert created["admin_url"] == f"https://flashpoll.test/b/admin#{created['admin_token']}"
    assert len(created["admin_token"]) == 32
    assert created["expires_at"] == "2027-01-29T08:00:00Z"  # 14 days

    board = snapshot(client, board_id)
    assert board["title"] == "Clinic retro"
    assert board["note"] == ""
    assert board["columns"] == [
        {"id": "c0", "name": "Keep"},
        {"id": "c1", "name": "Change"},
        {"id": "c2", "name": "Try Next Time"},
        {"id": "c3", "name": "Needs"},
    ]
    assert board["allow_anonymous"] is True
    assert board["votes_per_participant"] == 5
    assert board["status"] == "open"
    assert board["votes_hidden"] is False
    assert board["cards"] == []

    # Only the token's hash is stored.
    items = aws.scan(TableName=SETTINGS.boards_table)["Items"]
    assert created["admin_token"] not in str(items)


def test_create_board_with_custom_settings(client, make_board):
    created = make_board(
        title="  Dec 13 Softball Clinic: what should we do differently?  ",
        note="About the event, not people.\nNo notes about individual players.",
        columns=[" Went well ", "Fix", "Ideas"],
        allow_anonymous=False,
        votes_per_participant=3,
        expires_in_days=30,
    )
    board = snapshot(client, created["board_id"])
    assert board["title"] == "Dec 13 Softball Clinic: what should we do differently?"
    assert board["note"] == "About the event, not people.\nNo notes about individual players."
    assert [c["name"] for c in board["columns"]] == ["Went well", "Fix", "Ideas"]
    assert board["allow_anonymous"] is False
    assert board["votes_per_participant"] == 3
    assert board["expires_at"] == "2027-02-14T08:00:00Z"


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": "   "},
        {"title": "x" * 201},
        {"title": "two\nlines"},
        {"note": "x" * 1001},
        {"columns": ["Only one"]},
        {"columns": ["A", "B", "C", "D", "E", "F", "G"]},
        {"columns": ["Keep", "keep"]},
        {"columns": ["Keep", " "]},
        {"columns": ["Keep", "x" * 41]},
        {"votes_per_participant": 0},
        {"votes_per_participant": 11},
        {"expires_in_days": 3},
        {"expires_in_days": 60},
    ],
)
def test_create_board_rejects_invalid_input(client, overrides):
    response = client.post("/api/boards", json={"title": "Retro", **overrides})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize("days", [7, 14, 30])
def test_ttl_is_expiry_plus_grace(client, make_board, aws, days):
    created = make_board(expires_in_days=days)
    add_card(client, created["board_id"])
    expected_ttl = START + days * DAY + DAY
    items = aws.scan(TableName=SETTINGS.boards_table)["Items"]
    # Every item for the board (meta, state, card, participant, IP counter, admin pointer)
    # carries the board's ttl, so DynamoDB removes all of it.
    assert len(items) == 6
    assert {int(item["ttl"]["N"]) for item in items} == {expected_ttl}


def test_unknown_board(client):
    response = client.get("/api/boards/doesnotexist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "board_not_found"
    assert response.headers["cache-control"] == "no-store"


def test_board_gone_after_ttl_even_if_dynamodb_lags(client, make_board, frozen_clock):
    created = make_board(expires_in_days=7)
    frozen_clock.advance(hours=7 * 24 + 23)
    assert snapshot(client, created["board_id"])["status"] == "closed"
    frozen_clock.advance(hours=1)
    assert client.get(f"/api/boards/{created['board_id']}").status_code == 404


# --- snapshot caching -------------------------------------------------------------------------


def test_snapshot_is_cacheable_and_the_same_for_everyone(client, make_board):
    board_id = make_board()["board_id"]
    card_id = add_card(client, board_id).json()["card_id"]
    add_comment(client, board_id, card_id)

    responses = [
        client.get(f"/api/boards/{board_id}", headers=voter_headers(voter))
        for voter in (None, VOTER_A, VOTER_B)
    ]
    assert responses[0].headers["cache-control"] == "public, max-age=2"
    assert responses[0].json() == responses[1].json() == responses[2].json()

    fresh = client.get(f"/api/boards/{board_id}?fresh=abc123")
    assert fresh.json() == responses[0].json()


def test_writes_and_me_are_not_cacheable(client, make_board):
    board_id = make_board()["board_id"]
    assert add_card(client, board_id).headers["cache-control"] == "no-store"
    me = client.get(f"/api/boards/{board_id}/me", headers=voter_headers(VOTER_A))
    assert me.headers["cache-control"] == "no-store"


# --- cards ----------------------------------------------------------------------------------


def test_add_card(client, make_board):
    board_id = make_board()["board_id"]
    response = add_card(client, board_id, "  Stations were great\r\nKeep them  ", column_id="c2")
    assert response.status_code == 201
    card = response.json()
    assert card == {
        "card_id": card["card_id"],
        "column_id": "c2",
        "text": "Stations were great\nKeep them",
        "author": "Sam",
        "created_at": "2027-01-15T08:00:00Z",
        "edited": False,
        "votes": 0,
        "comments": [],
    }
    assert snapshot(client, board_id)["cards"] == [card]


@pytest.mark.parametrize(
    "body",
    [
        {"column_id": "c0", "text": "", "author_name": "Sam"},
        {"column_id": "c0", "text": "   ", "author_name": "Sam"},
        {"column_id": "c0", "text": "x" * 281, "author_name": "Sam"},
        {"column_id": "c0", "text": "bell\x07", "author_name": "Sam"},
        {"column_id": "c0", "text": "Hi"},  # no name and not anonymous
        {"column_id": "c0", "text": "Hi", "author_name": "x" * 41},
    ],
)
def test_add_card_rejects_invalid_input(client, make_board, body):
    board_id = make_board()["board_id"]
    response = client.post(
        f"/api/boards/{board_id}/cards", json=body, headers=voter_headers(VOTER_A)
    )
    assert response.status_code == 422
    assert snapshot(client, board_id)["cards"] == []


def test_add_card_to_unknown_column(client, make_board):
    board_id = make_board()["board_id"]
    response = add_card(client, board_id, column_id="c9")
    assert response.status_code == 422


def test_card_text_is_stored_as_plain_text(client, make_board):
    board_id = make_board()["board_id"]
    text = '<script>alert("x")</script> & <b>bold</b>'
    add_card(client, board_id, text)
    # Returned verbatim as JSON data; the frontend renders it as text, never as HTML.
    assert snapshot(client, board_id)["cards"][0]["text"] == text


def test_writes_require_voter_token(client, make_board):
    board_id = make_board()["board_id"]
    response = add_card(client, board_id, voter=None)
    assert response.status_code == 422
    assert "X-Voter-Token" in response.json()["error"]["message"]


def test_edit_own_card(client, make_board, frozen_clock):
    board_id = make_board()["board_id"]
    card_id = add_card(client, board_id).json()["card_id"]
    frozen_clock.advance(minutes=1)
    response = client.patch(
        f"/api/boards/{board_id}/cards/{card_id}",
        json={"text": "Stations were great, more coaches"},
        headers=voter_headers(VOTER_A),
    )
    assert response.status_code == 200
    card = card_by_id(snapshot(client, board_id), card_id)
    assert card["text"] == "Stations were great, more coaches"
    assert card["edited"] is True
    assert card["author"] == "Sam"


def test_cannot_edit_or_delete_someone_elses_card(client, make_board):
    board_id = make_board()["board_id"]
    card_id = add_card(client, board_id, voter=VOTER_A).json()["card_id"]

    edit = client.patch(
        f"/api/boards/{board_id}/cards/{card_id}",
        json={"text": "Hijacked"},
        headers=voter_headers(VOTER_B),
    )
    assert edit.status_code == 403
    assert edit.json()["error"]["code"] == "not_owner"

    delete = client.delete(
        f"/api/boards/{board_id}/cards/{card_id}", headers=voter_headers(VOTER_B)
    )
    assert delete.status_code == 403
    assert card_by_id(snapshot(client, board_id), card_id)["text"] == "Stations were great"


def test_delete_own_card_removes_its_comments(client, make_board, aws):
    board_id = make_board()["board_id"]
    card_id = add_card(client, board_id).json()["card_id"]
    other_id = add_card(client, board_id, "Other").json()["card_id"]
    add_comment(client, board_id, card_id)
    add_comment(client, board_id, other_id)

    response = client.delete(
        f"/api/boards/{board_id}/cards/{card_id}", headers=voter_headers(VOTER_A)
    )
    assert response.status_code == 204
    board = snapshot(client, board_id)
    assert [card["card_id"] for card in board["cards"]] == [other_id]

    keys = [item["sk"]["S"] for item in aws.scan(TableName=SETTINGS.boards_table)["Items"]]
    assert not any(key.startswith(f"card#{card_id}") for key in keys)

    again = client.delete(f"/api/boards/{board_id}/cards/{card_id}", headers=voter_headers(VOTER_A))
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "card_not_found"


def test_edit_missing_card(client, make_board):
    board_id = make_board()["board_id"]
    response = client.patch(
        f"/api/boards/{board_id}/cards/nope1234", json={"text": "x"}, headers=voter_headers(VOTER_A)
    )
    assert response.status_code == 404


# --- comments -------------------------------------------------------------------------------


def test_comments(client, make_board, frozen_clock):
    board_id = make_board()["board_id"]
    card_id = add_card(client, board_id).json()["card_id"]
    first = add_comment(client, board_id, card_id, "Agreed")
    assert first.status_code == 201
    frozen_clock.advance(minutes=1)
    add_comment(client, board_id, card_id, "Needs more balls", voter=VOTER_A, anonymous=True)

    comments = card_by_id(snapshot(client, board_id), card_id)["comments"]
    assert [(c["text"], c["author"]) for c in comments] == [
        ("Agreed", "Alex"),
        ("Needs more balls", None),
    ]


def test_comment_on_missing_card(client, make_board):
    board_id = make_board()["board_id"]
    response = add_comment(client, board_id, "nope1234")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "card_not_found"


# --- anonymous setting ----------------------------------------------------------------------


def test_anonymous_cards_rejected_when_board_disallows_them(client, make_board):
    board_id = make_board(allow_anonymous=False)["board_id"]
    response = add_card(client, board_id, anonymous=True)
    assert response.status_code == 422
    assert "display name" in response.json()["error"]["message"]

    card_id = add_card(client, board_id, name="Sam").json()["card_id"]
    assert add_comment(client, board_id, card_id, anonymous=True).status_code == 422
    assert add_comment(client, board_id, card_id, name="Alex").status_code == 201


def test_anonymous_flag_drops_any_name_sent(client, make_board):
    board_id = make_board()["board_id"]
    card = add_card(client, board_id, name="Sam", anonymous=True).json()
    assert card["author"] is None


# --- lock and expiry ------------------------------------------------------------------------


def test_locked_board_is_read_only_until_unlocked(client, make_board):
    created = make_board()
    board_id = created["board_id"]
    card_id = add_card(client, board_id).json()["card_id"]
    admin = admin_headers(created["admin_token"])

    assert client.post("/api/admin/board/lock", headers=admin).json()["status"] == "locked"
    assert snapshot(client, board_id)["status"] == "locked"

    blocked = [
        add_card(client, board_id),
        add_comment(client, board_id, card_id),
        client.patch(
            f"/api/boards/{board_id}/cards/{card_id}",
            json={"text": "x"},
            headers=voter_headers(VOTER_A),
        ),
        client.delete(f"/api/boards/{board_id}/cards/{card_id}", headers=voter_headers(VOTER_A)),
        client.put(f"/api/boards/{board_id}/cards/{card_id}/vote", headers=voter_headers(VOTER_A)),
    ]
    for response in blocked:
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "board_locked"
    assert len(snapshot(client, board_id)["cards"]) == 1  # still viewable

    assert client.post("/api/admin/board/unlock", headers=admin).json()["status"] == "open"
    assert add_card(client, board_id).status_code == 201


def test_expired_board_is_closed(client, make_board, frozen_clock):
    board_id = make_board(expires_in_days=7)["board_id"]
    frozen_clock.advance(hours=7 * 24)
    response = add_card(client, board_id)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "board_closed"


# --- limits ---------------------------------------------------------------------------------


def test_per_participant_card_limit(client, make_board, set_limits):
    set_limits(participant_cards=2)
    board_id = make_board()["board_id"]
    assert add_card(client, board_id, "1").status_code == 201
    assert add_card(client, board_id, "2").status_code == 201
    response = add_card(client, board_id, "3")
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "limit_reached"
    # Another participant is unaffected.
    assert add_card(client, board_id, "4", voter=VOTER_B).status_code == 201
    assert len(snapshot(client, board_id)["cards"]) == 3


def test_per_board_card_limit(client, make_board, set_limits):
    set_limits(board_cards=2)
    board_id = make_board()["board_id"]
    add_card(client, board_id, "1", voter=VOTER_A)
    add_card(client, board_id, "2", voter=VOTER_B)
    response = add_card(client, board_id, "3", voter=VOTER_A)
    assert response.status_code == 429
    assert response.json()["error"]["message"] == "This board is full"


def test_per_ip_write_limit(proxied_client, make_board, set_limits):
    set_limits(ip_writes=2)
    client = proxied_client
    board_id = make_board()["board_id"]
    # Different participants on the same network share the IP budget.
    assert add_card(client, board_id, "1", voter=VOTER_A, ip="203.0.113.7").status_code == 201
    assert add_card(client, board_id, "2", voter=VOTER_B, ip="203.0.113.7").status_code == 201
    blocked = add_card(client, board_id, "3", voter=VOTER_A, ip="203.0.113.7")
    assert blocked.status_code == 429
    assert "network" in blocked.json()["error"]["message"]
    assert add_card(client, board_id, "4", voter=VOTER_A, ip="198.51.100.2").status_code == 201
