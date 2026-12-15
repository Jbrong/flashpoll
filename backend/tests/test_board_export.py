from conftest import (
    VOTER_A,
    VOTER_B,
    VOTER_C,
    add_card,
    add_comment,
    admin_headers,
    cast_vote,
)

from flashpoll.board_export import csv_cell, md_escape, to_csv, to_markdown
from flashpoll.models import AdminBoardView, BoardColumn, CardView, CommentView

T = "2027-01-15T08:00:00Z"


def card(card_id, column_id, text, author, votes, comments=()):
    return CardView(
        card_id=card_id,
        column_id=column_id,
        text=text,
        author=author,
        created_at=T,
        edited=False,
        votes=votes,
        comments=[
            CommentView(comment_id=f"{card_id}-{i}", text=text, author=author, created_at=T)
            for i, (author, text) in enumerate(comments)
        ],
    )


BOARD = AdminBoardView(
    board_id="Xk3_9aQzLm2P",
    title="Dec 13 Softball Clinic",
    note="About the event, not people.",
    columns=[BoardColumn(id="c0", name="Keep"), BoardColumn(id="c1", name="Change")],
    allow_anonymous=True,
    votes_per_participant=5,
    created_at=T,
    expires_at=T,
    status="locked",
    votes_hidden=False,
    locked=True,
    hide_votes=False,
    deletes_at=T,
    cards=[
        card("a", "c0", "Stations", "Sam", 1),
        card("b", "c0", "Short lines", None, 4, [("Alex", "Yes"), (None, "More, please")]),
        card("c", "c0", "Snacks", "Jo", 1),
    ],
)


def test_csv_format():
    assert to_csv(BOARD) == (
        "Column,Card text,Author,Votes,Comments\r\n"
        'Keep,Short lines,Anonymous,4,"Alex: Yes\nAnonymous: More, please"\r\n'
        "Keep,Stations,Sam,1,\r\n"  # ties keep posting order
        "Keep,Snacks,Jo,1,\r\n"
    )


def test_csv_neutralises_formulas():
    assert csv_cell('=HYPERLINK("http://evil")') == '\'=HYPERLINK("http://evil")'
    for prefix in ("+", "-", "@", "\t", "\r"):
        assert csv_cell(prefix + "1") == "'" + prefix + "1"
    assert csv_cell("Fine") == "Fine"
    board = BOARD.model_copy(update={"cards": [card("x", "c1", "=1+1", "@admin", 0)]})
    assert to_csv(board).splitlines()[1] == "Change,'=1+1,'@admin,0,"


def test_markdown_format():
    assert to_markdown(BOARD) == (
        "# Dec 13 Softball Clinic\n"
        "\n"
        "> About the event, not people.\n"
        "\n"
        "_3 cards · 6 votes_\n"
        "\n"
        "## Keep\n"
        "\n"
        "- **4 votes** · Short lines — Anonymous\n"
        "  - Yes — Alex\n"
        "  - More, please — Anonymous\n"
        "- **1 vote** · Stations — Sam\n"
        "- **1 vote** · Snacks — Jo\n"
        "\n"
        "## Change\n"
        "\n"
        "_No cards._\n"
    )


def test_markdown_escapes_user_text():
    assert md_escape("**bold** [link](http://x) <img> # hi | ok") == (
        r"\*\*bold\*\* \[link\](http://x) \<img\> \# hi \| ok"
    )
    assert md_escape("- not a list\n1. nor this\n> nor a quote") == (
        "\\- not a list\n1\\. nor this\n\\> nor a quote"
    )
    board = BOARD.model_copy(
        update={"note": "", "cards": [card("x", "c1", "line one\n# line two", None, 2)]}
    )
    assert "- **2 votes** · line one\n  \\# line two — Anonymous\n" in to_markdown(board)


def test_export_endpoint(client, make_board):
    created = make_board(title="Clinic", columns=["Keep", "Change"])
    board_id = created["board_id"]
    card_id = add_card(client, board_id, "Stations", name="Sam").json()["card_id"]
    add_card(client, board_id, "Fewer drills", column_id="c1", anonymous=True)
    add_comment(client, board_id, card_id, "Agreed")
    cast_vote(client, board_id, card_id, voter=VOTER_A)
    cast_vote(client, board_id, card_id, voter=VOTER_B)
    cast_vote(client, board_id, card_id, voter=VOTER_C)
    headers = admin_headers(created["admin_token"])

    csv_response = client.get("/api/admin/board/export?format=csv", headers=headers)
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"] == "text/csv; charset=utf-8"
    assert csv_response.headers["content-disposition"] == (
        f'attachment; filename="flashpoll-board-{board_id}.csv"'
    )
    assert csv_response.headers["cache-control"] == "no-store"
    assert csv_response.text.splitlines()[1:] == [
        "Keep,Stations,Sam,3,Alex: Agreed",
        "Change,Fewer drills,Anonymous,0,",
    ]

    md_response = client.get("/api/admin/board/export?format=md", headers=headers)
    assert md_response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert "- **3 votes** · Stations — Sam\n  - Agreed — Alex\n" in md_response.text

    # Exports include counts even while they're hidden from participants.
    client.patch("/api/admin/board", json={"hide_votes": True}, headers=headers)
    assert (
        "Keep,Stations,Sam,3"
        in client.get("/api/admin/board/export?format=csv", headers=headers).text
    )

    assert client.get("/api/admin/board/export?format=pdf", headers=headers).status_code == 422
