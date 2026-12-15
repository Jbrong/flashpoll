"""CSV and Markdown exports of a retro board (docs/spec.md, 6.4).

Both are built from the admin view, which has already dropped owner hashes, so an export can
only contain what the admin sees. Anonymous authors are written as "Anonymous".
"""

import csv
import io
import re

from .models import AdminBoardView, CardView

ANONYMOUS = "Anonymous"
# Spreadsheets run cells starting with these as formulas ("CSV injection").
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
# Characters with meaning in Markdown, escaped wherever they appear in user text.
MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]<>|~#!])")
# List markers only mean something at the start of a line ("- x", "+ x", "1. x").
MARKDOWN_LINE_START = re.compile(r"^(\s*)(?:([-+])|(\d+)\.)(?=\s|$)")


def author(name: str | None) -> str:
    return name if name else ANONYMOUS


def cards_by_column(board: AdminBoardView) -> list[tuple[str, list[CardView]]]:
    """Columns in board order, each with its cards sorted by votes, highest first."""
    sections = []
    for column in board.columns:
        cards = [card for card in board.cards if card.column_id == column.id]
        # Stable sort: equal votes keep their posting order.
        cards.sort(key=lambda card: -(card.votes or 0))
        sections.append((column.name, cards))
    return sections


# --- CSV --------------------------------------------------------------------


def csv_cell(value: str) -> str:
    return f"'{value}" if value.startswith(FORMULA_PREFIXES) else value


def to_csv(board: AdminBoardView) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["Column", "Card text", "Author", "Votes", "Comments"])
    for column, cards in cards_by_column(board):
        for card in cards:
            comments = "\n".join(
                f"{author(comment.author)}: {comment.text}" for comment in card.comments
            )
            writer.writerow(
                [
                    csv_cell(column),
                    csv_cell(card.text),
                    csv_cell(author(card.author)),
                    card.votes or 0,
                    csv_cell(comments),
                ]
            )
    return out.getvalue()


# --- Markdown ---------------------------------------------------------------


def md_escape(text: str) -> str:
    """Escape user text so it renders literally. Newlines become separate lines; the caller
    indents continuation lines."""
    lines = []
    for line in text.split("\n"):
        line = MARKDOWN_SPECIAL.sub(r"\\\1", line)
        line = MARKDOWN_LINE_START.sub(_escape_line_start, line)
        lines.append(line)
    return "\n".join(lines)


def _escape_line_start(match: re.Match) -> str:
    indent, bullet, number = match.groups()
    return f"{indent}\\{bullet}" if bullet else f"{indent}{number}\\."


def _indent_continuation(text: str, indent: str) -> str:
    return text.replace("\n", "\n" + indent)


def to_markdown(board: AdminBoardView) -> str:
    lines = [f"# {md_escape(board.title)}", ""]
    if board.note:
        lines += ["> " + line for line in md_escape(board.note).split("\n")]
        lines.append("")
    total_votes = sum(card.votes or 0 for card in board.cards)
    lines += [
        f"_{len(board.cards)} {_plural(len(board.cards), 'card')} · "
        f"{total_votes} {_plural(total_votes, 'vote')}_",
        "",
    ]
    for column, cards in cards_by_column(board):
        lines += [f"## {md_escape(column)}", ""]
        if not cards:
            lines += ["_No cards._", ""]
            continue
        for card in cards:
            votes = card.votes or 0
            text = _indent_continuation(md_escape(card.text), "  ")
            by = md_escape(author(card.author))
            lines.append(f"- **{votes} {_plural(votes, 'vote')}** · {text} — {by}")
            for comment in card.comments:
                comment_text = _indent_continuation(md_escape(comment.text), "    ")
                lines.append(f"  - {comment_text} — {md_escape(author(comment.author))}")
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def _plural(count: int, noun: str) -> str:
    return noun if count == 1 else f"{noun}s"
