"""DynamoDB access for retro boards (docs/spec.md, 6.5). All board reads and writes go
through BoardStore; it knows the item layout, BoardService knows the rules."""

import time
from dataclasses import dataclass

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from .config import Settings
from .store import _plain

META = "meta"
STATE = "state"
TRANSACT_ATTEMPTS = 4


def card_sk(card_id: str) -> str:
    return f"card#{card_id}"


def comment_sk(card_id: str, comment_id: str) -> str:
    return f"card#{card_id}#cm#{comment_id}"


def participant_sk(owner: str) -> str:
    return f"p#{owner}"


def ip_sk(ip_hash: str) -> str:
    return f"ip#{ip_hash}"


def admin_pointer_id(admin_token_hash: str) -> str:
    return f"admin#{admin_token_hash}"


class BoardIdTaken(Exception):
    pass


class Rejected(Exception):
    """A write's condition failed. `parts` names which: state, card, comment, participant, ip."""

    def __init__(self, parts: set[str]):
        super().__init__(", ".join(sorted(parts)))
        self.parts = parts


@dataclass(frozen=True)
class Writer:
    """Who is writing, and the board facts every participant write needs."""

    board_id: str
    owner: str  # per-board hash of the voter token
    ip_hash: str  # per-board hash of the client IP
    now: int
    ttl: int


@dataclass(frozen=True)
class Limits:
    ip_writes: int
    board_cards: int = 0
    board_comments: int = 0
    participant_cards: int = 0
    participant_comments: int = 0


class BoardStore:
    def __init__(self, settings: Settings):
        resource = boto3.resource(
            "dynamodb", region_name=settings.aws_region, endpoint_url=settings.dynamodb_url
        )
        self.client = resource.meta.client
        self.table = resource.Table(settings.boards_table)

    # --- create -----------------------------------------------------------

    def create_board(self, meta: dict, state: dict, admin_token_hash: str) -> None:
        board_id = meta["board_id"]
        try:
            self._transact(
                [
                    (
                        "meta",
                        {
                            "Put": {
                                "TableName": self.table.name,
                                "Item": {**meta, "sk": META},
                                "ConditionExpression": "attribute_not_exists(board_id)",
                            }
                        },
                    ),
                    (
                        "state",
                        {"Put": {"TableName": self.table.name, "Item": {**state, "sk": STATE}}},
                    ),
                    (
                        "admin",
                        {
                            "Put": {
                                "TableName": self.table.name,
                                "Item": {
                                    "board_id": admin_pointer_id(admin_token_hash),
                                    "sk": META,
                                    "target": board_id,
                                    "ttl": state["ttl"],
                                },
                                "ConditionExpression": "attribute_not_exists(board_id)",
                            }
                        },
                    ),
                ]
            )
        except Rejected as err:
            raise BoardIdTaken() from err

    # --- reads ------------------------------------------------------------

    def board_items(self, board_id: str, consistent: bool) -> list[dict]:
        """Every item in the board's partition (meta, state, cards, comments, participants)."""
        query = {
            "KeyConditionExpression": Key("board_id").eq(board_id),
            "ConsistentRead": consistent,
        }
        items: list[dict] = []
        while True:
            page = self.table.query(**query)
            items.extend(page["Items"])
            if "LastEvaluatedKey" not in page:
                return _plain(items)
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def get(self, board_id: str, sk: str) -> dict | None:
        item = self.table.get_item(Key={"board_id": board_id, "sk": sk}, ConsistentRead=True).get(
            "Item"
        )
        return _plain(item) if item else None

    def admin_target(self, admin_token_hash: str) -> str | None:
        pointer = self.get(admin_pointer_id(admin_token_hash), META)
        return pointer["target"] if pointer else None

    def existing_cards(self, board_id: str, card_ids: set[str]) -> set[str]:
        """Which of `card_ids` still exist (at most a board's vote limit, so one batch)."""
        if not card_ids:
            return set()
        keys = [{"board_id": board_id, "sk": card_sk(card_id)} for card_id in card_ids]
        found: set[str] = set()
        request = {
            self.table.name: {"Keys": keys, "ConsistentRead": True, "ProjectionExpression": "sk"}
        }
        while request:
            response = self.client.batch_get_item(RequestItems=request)
            for item in response["Responses"].get(self.table.name, []):
                found.add(item["sk"].removeprefix("card#"))
            request = response.get("UnprocessedKeys") or None
        return found

    # --- participant writes -----------------------------------------------

    def add_card(self, writer: Writer, card: dict, limits: Limits) -> None:
        card_id = card["card_id"]
        self._transact(
            [
                self._state_counter(writer, "card_count", 1, limits.board_cards),
                self._participant_posts(writer, "card_posts", limits.participant_cards, card_id),
                self._ip_counter(writer, limits),
                (
                    "card",
                    {
                        "Put": {
                            "TableName": self.table.name,
                            "Item": {
                                **_without_none(card),
                                "board_id": writer.board_id,
                                "sk": card_sk(card_id),
                                "owner": writer.owner,
                                "ttl": writer.ttl,
                            },
                            "ConditionExpression": "attribute_not_exists(sk)",
                        }
                    },
                ),
            ]
        )

    def edit_card(self, writer: Writer, card_id: str, text: str, limits: Limits) -> dict:
        self._transact(
            [
                self._state_open_check(writer),
                self._ip_counter(writer, limits),
                (
                    "card",
                    {
                        "Update": {
                            "TableName": self.table.name,
                            "Key": {"board_id": writer.board_id, "sk": card_sk(card_id)},
                            "UpdateExpression": "SET #text = :text, edited_at = :now",
                            "ConditionExpression": "attribute_exists(sk) AND #owner = :owner",
                            "ExpressionAttributeNames": {"#text": "text", "#owner": "owner"},
                            "ExpressionAttributeValues": {
                                ":text": text,
                                ":now": writer.now,
                                ":owner": writer.owner,
                            },
                        }
                    },
                ),
            ]
        )
        return self.get(writer.board_id, card_sk(card_id))

    def delete_card(self, board_id: str, card_id: str, *, owner: str | None, now: int) -> None:
        """Delete a card and its comments. With `owner`, only that participant's card and only
        while the board is open; without (admin moderation), any card in any state."""
        state_condition = "attribute_exists(board_id)"
        values: dict = {":one": 1}
        card_condition = "attribute_exists(sk)"
        names: dict = {}
        card_values: dict = {}
        if owner is not None:
            state_condition += " AND locked = :false AND expires_at > :now"
            values.update({":false": False, ":now": now})
            card_condition += " AND #owner = :owner"
            names["#owner"] = "owner"
            card_values[":owner"] = owner

        card_delete = {
            "TableName": self.table.name,
            "Key": {"board_id": board_id, "sk": card_sk(card_id)},
            "ConditionExpression": card_condition,
        }
        if names:
            card_delete["ExpressionAttributeNames"] = names
            card_delete["ExpressionAttributeValues"] = card_values
        self._transact(
            [
                (
                    "state",
                    {
                        "Update": {
                            "TableName": self.table.name,
                            "Key": {"board_id": board_id, "sk": STATE},
                            "UpdateExpression": "SET card_count = card_count - :one",
                            "ConditionExpression": state_condition,
                            "ExpressionAttributeValues": values,
                        }
                    },
                ),
                ("card", {"Delete": card_delete}),
            ]
        )

        # The card is gone, so its comments are unreachable; clean them up and give back
        # their share of the board's comment cap.
        removed = self._delete_prefix(board_id, f"{card_sk(card_id)}#cm#")
        if removed:
            self._adjust_state(board_id, "comment_count", -removed)

    def add_comment(self, writer: Writer, card_id: str, comment: dict, limits: Limits) -> None:
        self._transact(
            [
                self._state_counter(writer, "comment_count", 1, limits.board_comments),
                (
                    "card",
                    {
                        "ConditionCheck": {
                            "TableName": self.table.name,
                            "Key": {"board_id": writer.board_id, "sk": card_sk(card_id)},
                            "ConditionExpression": "attribute_exists(sk)",
                        }
                    },
                ),
                self._participant_posts(writer, "comment_posts", limits.participant_comments),
                self._ip_counter(writer, limits),
                (
                    "comment",
                    {
                        "Put": {
                            "TableName": self.table.name,
                            "Item": {
                                **_without_none(comment),
                                "board_id": writer.board_id,
                                "sk": comment_sk(card_id, comment["comment_id"]),
                                "owner": writer.owner,
                                "ttl": writer.ttl,
                            },
                            "ConditionExpression": "attribute_not_exists(sk)",
                        }
                    },
                ),
            ]
        )

    def delete_comment(self, board_id: str, card_id: str, comment_id: str) -> None:
        """Admin moderation: delete one comment, in any board state."""
        self._transact(
            [
                (
                    "state",
                    {
                        "Update": {
                            "TableName": self.table.name,
                            "Key": {"board_id": board_id, "sk": STATE},
                            "UpdateExpression": "SET comment_count = comment_count - :one",
                            "ConditionExpression": "attribute_exists(board_id)",
                            "ExpressionAttributeValues": {":one": 1},
                        }
                    },
                ),
                (
                    "comment",
                    {
                        "Delete": {
                            "TableName": self.table.name,
                            "Key": {"board_id": board_id, "sk": comment_sk(card_id, comment_id)},
                            "ConditionExpression": "attribute_exists(sk)",
                        }
                    },
                ),
            ]
        )

    def get_participant(self, board_id: str, owner: str) -> dict | None:
        return self.get(board_id, participant_sk(owner))

    def set_votes(
        self,
        writer: Writer,
        votes: set[str],
        seen_version: int | None,
        limits: Limits,
        check_card: str | None,
    ) -> None:
        """Replace the participant's vote set, if nobody changed it since `seen_version`
        (rejected part "participant" otherwise: re-read and try again)."""
        names = {"#ttl": "ttl"}
        values: dict = {":ttl": writer.ttl, ":next": (seen_version or 0) + 1}
        if votes:
            update = "SET votes = :votes, ver = :next, #ttl = :ttl"
            values[":votes"] = votes
        else:
            update = "REMOVE votes SET ver = :next, #ttl = :ttl"
        if seen_version is None:
            condition = "attribute_not_exists(ver)"
        else:
            condition = "ver = :seen"
            values[":seen"] = seen_version

        items = [
            self._state_open_check(writer),
            self._ip_counter(writer, limits),
            (
                "participant",
                {
                    "Update": {
                        "TableName": self.table.name,
                        "Key": {"board_id": writer.board_id, "sk": participant_sk(writer.owner)},
                        "UpdateExpression": update,
                        "ConditionExpression": condition,
                        "ExpressionAttributeNames": names,
                        "ExpressionAttributeValues": values,
                    }
                },
            ),
        ]
        if check_card:
            items.append(
                (
                    "card",
                    {
                        "ConditionCheck": {
                            "TableName": self.table.name,
                            "Key": {"board_id": writer.board_id, "sk": card_sk(check_card)},
                            "ConditionExpression": "attribute_exists(sk)",
                        }
                    },
                )
            )
        self._transact(items)

    # --- admin writes -----------------------------------------------------

    def update_state(self, board_id: str, **fields) -> None:
        names = {f"#{name}": name for name in fields}
        values = {f":{name}": value for name, value in fields.items()}
        try:
            self.table.update_item(
                Key={"board_id": board_id, "sk": STATE},
                UpdateExpression="SET " + ", ".join(f"#{name} = :{name}" for name in fields),
                ConditionExpression="attribute_exists(board_id)",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
        except ClientError as err:
            if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Rejected({"state"}) from err
            raise

    def delete_board(self, board_id: str, admin_token_hash: str, budget_seconds: float) -> int:
        """Make the board unreachable at once, then delete what's left within the time budget.
        Returns how many items were left for TTL to remove."""
        deadline = time.monotonic() + budget_seconds
        self.table.delete_item(Key={"board_id": admin_pointer_id(admin_token_hash), "sk": META})
        self.table.delete_item(Key={"board_id": board_id, "sk": META})
        self.table.delete_item(Key={"board_id": board_id, "sk": STATE})
        return self._delete_prefix(board_id, None, deadline=deadline, count_left=True)

    # --- helpers ----------------------------------------------------------

    def _state_open_check(self, writer: Writer) -> tuple[str, dict]:
        return (
            "state",
            {
                "ConditionCheck": {
                    "TableName": self.table.name,
                    "Key": {"board_id": writer.board_id, "sk": STATE},
                    "ConditionExpression": "attribute_exists(board_id) AND locked = :false "
                    "AND expires_at > :now",
                    "ExpressionAttributeValues": {":false": False, ":now": writer.now},
                }
            },
        )

    def _state_counter(self, writer: Writer, field: str, delta: int, cap: int) -> tuple[str, dict]:
        return (
            "state",
            {
                "Update": {
                    "TableName": self.table.name,
                    "Key": {"board_id": writer.board_id, "sk": STATE},
                    "UpdateExpression": "SET #count = #count + :delta",
                    "ConditionExpression": "attribute_exists(board_id) AND locked = :false "
                    "AND expires_at > :now AND #count < :cap",
                    "ExpressionAttributeNames": {"#count": field},
                    "ExpressionAttributeValues": {
                        ":delta": delta,
                        ":false": False,
                        ":now": writer.now,
                        ":cap": cap,
                    },
                }
            },
        )

    def _participant_posts(
        self, writer: Writer, field: str, cap: int, card_id: str | None = None
    ) -> tuple[str, dict]:
        update = "SET #posts = if_not_exists(#posts, :zero) + :one, #ttl = :ttl"
        values: dict = {":zero": 0, ":one": 1, ":cap": cap, ":ttl": writer.ttl}
        if card_id:
            update += " ADD cards :card"
            values[":card"] = {card_id}
        return (
            "participant",
            {
                "Update": {
                    "TableName": self.table.name,
                    "Key": {"board_id": writer.board_id, "sk": participant_sk(writer.owner)},
                    "UpdateExpression": update,
                    "ConditionExpression": "attribute_not_exists(#posts) OR #posts < :cap",
                    "ExpressionAttributeNames": {"#posts": field, "#ttl": "ttl"},
                    "ExpressionAttributeValues": values,
                }
            },
        )

    def _ip_counter(self, writer: Writer, limits: Limits) -> tuple[str, dict]:
        return (
            "ip",
            {
                "Update": {
                    "TableName": self.table.name,
                    "Key": {"board_id": writer.board_id, "sk": ip_sk(writer.ip_hash)},
                    "UpdateExpression": "SET writes = if_not_exists(writes, :zero) + :one, "
                    "#ttl = :ttl",
                    "ConditionExpression": "attribute_not_exists(writes) OR writes < :cap",
                    "ExpressionAttributeNames": {"#ttl": "ttl"},
                    "ExpressionAttributeValues": {
                        ":zero": 0,
                        ":one": 1,
                        ":cap": limits.ip_writes,
                        ":ttl": writer.ttl,
                    },
                }
            },
        )

    def _adjust_state(self, board_id: str, field: str, delta: int) -> None:
        try:
            self.table.update_item(
                Key={"board_id": board_id, "sk": STATE},
                UpdateExpression="SET #field = #field + :delta",
                ConditionExpression="attribute_exists(board_id)",
                ExpressionAttributeNames={"#field": field},
                ExpressionAttributeValues={":delta": delta},
            )
        except ClientError as err:
            if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise

    def _delete_prefix(
        self,
        board_id: str,
        prefix: str | None,
        *,
        deadline: float | None = None,
        count_left: bool = False,
    ) -> int:
        """Delete the board's items whose sort key starts with `prefix` (all, if None).
        Returns how many were deleted, or with `count_left`, how many were left undeleted
        because the deadline passed."""
        condition = Key("board_id").eq(board_id)
        if prefix:
            condition &= Key("sk").begins_with(prefix)
        query = {"KeyConditionExpression": condition, "ProjectionExpression": "board_id, sk"}
        deleted = left = 0
        with self.table.batch_writer() as batch:
            while True:
                page = self.table.query(**query)
                for item in page["Items"]:
                    if deadline is not None and time.monotonic() > deadline:
                        left += 1
                        continue
                    batch.delete_item(Key={"board_id": item["board_id"], "sk": item["sk"]})
                    deleted += 1
                if "LastEvaluatedKey" not in page:
                    break
                query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return left if count_left else deleted

    def _transact(self, named_items: list[tuple[str, dict]]) -> None:
        """Run a transaction. Raises Rejected naming the parts whose conditions failed.
        Retries transactions that only collided with a concurrent write."""
        items = [item for _, item in named_items]
        for attempt in range(TRANSACT_ATTEMPTS):
            try:
                self.client.transact_write_items(TransactItems=items)
                return
            except ClientError as err:
                if err.response["Error"]["Code"] != "TransactionCanceledException":
                    raise
                reasons = err.response.get("CancellationReasons", [])
                failed = {
                    named_items[i][0]
                    for i, reason in enumerate(reasons)
                    if reason.get("Code") == "ConditionalCheckFailed"
                }
                if failed:
                    raise Rejected(failed) from err
                conflict = any(reason.get("Code") == "TransactionConflict" for reason in reasons)
                if not conflict or attempt == TRANSACT_ATTEMPTS - 1:
                    raise
                time.sleep(0.05 * (attempt + 1))


def _without_none(item: dict) -> dict:
    """DynamoDB items leave out absent values (e.g. author_name on anonymous cards)."""
    return {key: value for key, value in item.items() if value is not None}
