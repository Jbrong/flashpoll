import dataclasses

import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from flashpoll import clock
from flashpoll.config import Settings
from flashpoll.main import create_app
from flashpoll.tables import create_tables

SETTINGS = Settings(app_url="https://flashpoll.test", cors_origins=[])
START = 1_800_000_000

VOTER_A = "voter-token-aaaaaaaa"
VOTER_B = "voter-token-bbbbbbbb"


@pytest.fixture(autouse=True)
def aws(monkeypatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "testing")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        client = boto3.client("dynamodb", region_name=SETTINGS.aws_region)
        create_tables(client, SETTINGS.polls_table, SETTINGS.votes_table, SETTINGS.boards_table)
        yield client


class Clock:
    def __init__(self, monkeypatch):
        self.time = START
        monkeypatch.setattr(clock, "now", lambda: self.time)

    def advance(self, *, minutes: int = 0, hours: int = 0) -> None:
        self.time += minutes * 60 + hours * 3600


@pytest.fixture
def frozen_clock(monkeypatch) -> Clock:
    return Clock(monkeypatch)


@pytest.fixture
def client(aws, frozen_clock) -> TestClient:
    return TestClient(create_app(SETTINGS), raise_server_exceptions=False)


@pytest.fixture
def proxied_client(aws, frozen_clock):
    """A client behind "CloudFront": the client IP comes from CloudFront-Viewer-Address."""
    settings = Settings(**{**SETTINGS.__dict__, "client_ip_header": "CloudFront-Viewer-Address"})
    return TestClient(create_app(settings), raise_server_exceptions=False)


@pytest.fixture
def make_poll(client):
    def make(**overrides) -> dict:
        body = {
            "question": "Lunch?",
            "options": ["Pizza", "Tacos", "Salad"],
            "expires_in_minutes": 60,
            "vote_control": "open",
            "results_visibility": "live",
            **overrides,
        }
        response = client.post("/api/polls", json=body)
        assert response.status_code == 201, response.text
        return response.json()

    return make


def vote(client, poll_id: str, option_index: int, voter: str | None = None, ip: str | None = None):
    headers = {}
    if voter:
        headers["X-Voter-Token"] = voter
    if ip:
        headers["CloudFront-Viewer-Address"] = f"{ip}:4567"
    return client.post(
        f"/api/polls/{poll_id}/votes", json={"option_index": option_index}, headers=headers
    )


def admin_headers(token: str) -> dict:
    return {"X-Admin-Token": token}


# --- retro boards -------------------------------------------------------------

VOTER_C = "voter-token-cccccccc"


@pytest.fixture
def set_limits(monkeypatch):
    """Lower the board anti-abuse limits for a test: set_limits(participant_cards=2)."""
    from flashpoll import board_service

    def set_(**limits) -> None:
        monkeypatch.setattr(
            board_service, "LIMITS", dataclasses.replace(board_service.LIMITS, **limits)
        )

    return set_


@pytest.fixture
def make_board(client):
    def make(**overrides) -> dict:
        response = client.post("/api/boards", json={"title": "Clinic retro", **overrides})
        assert response.status_code == 201, response.text
        return response.json()

    return make


def voter_headers(voter: str | None, ip: str | None = None) -> dict:
    headers = {}
    if voter:
        headers["X-Voter-Token"] = voter
    if ip:
        headers["CloudFront-Viewer-Address"] = f"{ip}:4567"
    return headers


def add_card(
    client,
    board_id: str,
    text: str = "Stations were great",
    *,
    voter: str | None = VOTER_A,
    column_id: str = "c0",
    name: str | None = "Sam",
    anonymous: bool = False,
    ip: str | None = None,
):
    return client.post(
        f"/api/boards/{board_id}/cards",
        json={"column_id": column_id, "text": text, "author_name": name, "anonymous": anonymous},
        headers=voter_headers(voter, ip),
    )


def add_comment(
    client,
    board_id: str,
    card_id: str,
    text: str = "Agreed",
    *,
    voter: str | None = VOTER_B,
    name: str | None = "Alex",
    anonymous: bool = False,
):
    return client.post(
        f"/api/boards/{board_id}/cards/{card_id}/comments",
        json={"text": text, "author_name": name, "anonymous": anonymous},
        headers=voter_headers(voter),
    )


def cast_vote(client, board_id: str, card_id: str, voter: str | None = VOTER_A, ip=None):
    return client.put(
        f"/api/boards/{board_id}/cards/{card_id}/vote", headers=voter_headers(voter, ip)
    )


def remove_vote(client, board_id: str, card_id: str, voter: str | None = VOTER_A):
    return client.delete(
        f"/api/boards/{board_id}/cards/{card_id}/vote", headers=voter_headers(voter)
    )


def snapshot(client, board_id: str, voter: str | None = None) -> dict:
    response = client.get(f"/api/boards/{board_id}", headers=voter_headers(voter))
    assert response.status_code == 200, response.text
    return response.json()


def card_by_id(board: dict, card_id: str) -> dict:
    return next(card for card in board["cards"] if card["card_id"] == card_id)
