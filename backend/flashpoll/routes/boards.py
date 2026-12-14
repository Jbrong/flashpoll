from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from ..board_service import BoardService
from ..config import Settings
from ..deps import get_board_service, get_settings
from ..models import (
    BoardView,
    CardView,
    CommentView,
    CreateBoardRequest,
    CreateBoardResponse,
    CreateCardRequest,
    CreateCommentRequest,
    EditCardRequest,
    ParticipantView,
)
from ..security import client_ip

router = APIRouter(prefix="/api/boards", tags=["boards"])

Service = Annotated[BoardService, Depends(get_board_service)]
AppSettings = Annotated[Settings, Depends(get_settings)]
# The same per-browser token polls use; here it is the participant ID (docs/spec.md, 6.2).
VoterToken = Annotated[
    str | None,
    Header(alias="X-Voter-Token", min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
]

# The snapshot is identical for every caller, so CloudFront may cache it briefly
# (docs/spec.md, 6.6). Every other board response is marked no-store in main.py.
SNAPSHOT_CACHE_CONTROL = "public, max-age=2"


@router.post("", status_code=201)
def create_board(body: CreateBoardRequest, service: Service) -> CreateBoardResponse:
    return service.create_board(body)


@router.get("/{board_id}")
def get_board(
    board_id: str,
    service: Service,
    response: Response,
    fresh: Annotated[str | None, Query(max_length=32)] = None,
) -> BoardView:
    view = service.get_board(board_id, fresh=bool(fresh))
    response.headers["Cache-Control"] = SNAPSHOT_CACHE_CONTROL
    return view


@router.get("/{board_id}/me")
def get_me(board_id: str, service: Service, voter_token: VoterToken = None) -> ParticipantView:
    return service.get_me(board_id, voter_token)


@router.post("/{board_id}/cards", status_code=201)
def add_card(
    board_id: str,
    body: CreateCardRequest,
    request: Request,
    service: Service,
    settings: AppSettings,
    voter_token: VoterToken = None,
) -> CardView:
    ip = client_ip(request, settings.client_ip_header)
    return service.add_card(board_id, body, voter_token, ip)


@router.patch("/{board_id}/cards/{card_id}")
def edit_card(
    board_id: str,
    card_id: str,
    body: EditCardRequest,
    request: Request,
    service: Service,
    settings: AppSettings,
    voter_token: VoterToken = None,
) -> CardView:
    ip = client_ip(request, settings.client_ip_header)
    return service.edit_card(board_id, card_id, body.text, voter_token, ip)


@router.delete("/{board_id}/cards/{card_id}", status_code=204)
def delete_card(
    board_id: str, card_id: str, service: Service, voter_token: VoterToken = None
) -> Response:
    service.delete_card(board_id, card_id, voter_token)
    return Response(status_code=204)


@router.post("/{board_id}/cards/{card_id}/comments", status_code=201)
def add_comment(
    board_id: str,
    card_id: str,
    body: CreateCommentRequest,
    request: Request,
    service: Service,
    settings: AppSettings,
    voter_token: VoterToken = None,
) -> CommentView:
    ip = client_ip(request, settings.client_ip_header)
    return service.add_comment(board_id, card_id, body, voter_token, ip)


@router.put("/{board_id}/cards/{card_id}/vote")
def add_vote(
    board_id: str,
    card_id: str,
    request: Request,
    service: Service,
    settings: AppSettings,
    voter_token: VoterToken = None,
) -> ParticipantView:
    ip = client_ip(request, settings.client_ip_header)
    return service.vote(board_id, card_id, voter_token, ip, add=True)


@router.delete("/{board_id}/cards/{card_id}/vote")
def remove_vote(
    board_id: str,
    card_id: str,
    request: Request,
    service: Service,
    settings: AppSettings,
    voter_token: VoterToken = None,
) -> ParticipantView:
    ip = client_ip(request, settings.client_ip_header)
    return service.vote(board_id, card_id, voter_token, ip, add=False)
