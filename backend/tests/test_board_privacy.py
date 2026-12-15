"""Anonymous identity must never leave the server: not in API responses, not in exports
(docs/spec.md, 6.2)."""

from conftest import (
    SETTINGS,
    VOTER_A,
    VOTER_B,
    VOTER_C,
    add_card,
    add_comment,
    admin_headers,
    cast_vote,
    voter_headers,
)

from flashpoll.security import scoped_hash

SECRET_NAME = "Secret Sam"


def test_anonymous_identity_never_leaks(client, make_board, aws):
    created = make_board()
    board_id = created["board_id"]
    admin = admin_headers(created["admin_token"])

    # VOTER_A posts anonymously, even sending a name, which must be dropped.
    anon_card = add_card(client, board_id, "Too much waiting", name=SECRET_NAME, anonymous=True)
    card_id = anon_card.json()["card_id"]
    anon_comment = add_comment(
        client, board_id, card_id, "Same", voter=VOTER_A, name=SECRET_NAME, anonymous=True
    )
    named = add_card(client, board_id, "Great stations", voter=VOTER_B, name="Alex")
    cast_vote(client, board_id, card_id, voter=VOTER_A)
    cast_vote(client, board_id, card_id, voter=VOTER_C)

    responses = [
        anon_card,
        anon_comment,
        named,
        client.get(f"/api/boards/{board_id}"),
        client.get(f"/api/boards/{board_id}", headers=voter_headers(VOTER_A)),
        client.get(f"/api/boards/{board_id}?fresh=1"),
        client.get(f"/api/boards/{board_id}/me", headers=voter_headers(VOTER_B)),
        client.get(f"/api/boards/{board_id}/me", headers=voter_headers(VOTER_C)),
        client.get("/api/admin/board", headers=admin),
        client.get("/api/admin/board/export?format=csv", headers=admin),
        client.get("/api/admin/board/export?format=md", headers=admin),
    ]

    secrets = [
        VOTER_A,
        scoped_hash(board_id, VOTER_A),
        SECRET_NAME,
        "owner",
        "p#",
    ]
    for response in responses:
        assert response.status_code in (200, 201), response.text
        for secret in secrets:
            assert secret not in response.text, (secret, response.request.url)

    # Anonymous items say so explicitly in exports.
    assert "Too much waiting,Anonymous,2" in responses[9].text
    assert "Too much waiting — Anonymous" in responses[10].text
    assert "Alex" in responses[9].text

    # The anonymous name was never even stored.
    assert SECRET_NAME not in str(aws.scan(TableName=SETTINGS.boards_table)["Items"])
    # Neither are raw voter tokens: only per-board hashes.
    assert VOTER_A not in str(aws.scan(TableName=SETTINGS.boards_table)["Items"])


def test_named_participants_are_not_linkable_to_their_anonymous_posts(client, make_board):
    """A participant's named and anonymous cards share no identifier in the snapshot."""
    board_id = make_board()["board_id"]
    add_card(client, board_id, "Named", name="Sam")
    add_card(client, board_id, "Anon", anonymous=True)
    cards = client.get(f"/api/boards/{board_id}").json()["cards"]
    assert [set(card) for card in cards] == [
        {"card_id", "column_id", "text", "author", "created_at", "edited", "votes", "comments"}
    ] * 2
