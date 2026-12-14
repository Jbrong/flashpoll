from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response

from ..board_export import to_csv, to_markdown
from ..board_service import BoardService
from ..deps import get_board_service
from ..models import AdminBoardView, BoardSettingsRequest
from .admin import AdminToken

router = APIRouter(prefix="/api/admin/board", tags=["admin"])

Service = Annotated[BoardService, Depends(get_board_service)]

EXPORT_TYPES = {
    "csv": ("text/csv; charset=utf-8", "csv"),
    "md": ("text/markdown; charset=utf-8", "md"),
}


@router.get("")
def get_admin_board(service: Service, admin_token: AdminToken = None) -> AdminBoardView:
    return service.admin_view(admin_token)


@router.post("/lock")
def lock_board(service: Service, admin_token: AdminToken = None) -> AdminBoardView:
    return service.admin_set(admin_token, locked=True)


@router.post("/unlock")
def unlock_board(service: Service, admin_token: AdminToken = None) -> AdminBoardView:
    return service.admin_set(admin_token, locked=False)


@router.patch("")
def update_settings(
    body: BoardSettingsRequest, service: Service, admin_token: AdminToken = None
) -> AdminBoardView:
    return service.admin_set(admin_token, hide_votes=body.hide_votes)


@router.delete("/cards/{card_id}", status_code=204)
def delete_card(card_id: str, service: Service, admin_token: AdminToken = None) -> Response:
    service.admin_delete_card(admin_token, card_id)
    return Response(status_code=204)


@router.delete("/cards/{card_id}/comments/{comment_id}", status_code=204)
def delete_comment(
    card_id: str, comment_id: str, service: Service, admin_token: AdminToken = None
) -> Response:
    service.admin_delete_comment(admin_token, card_id, comment_id)
    return Response(status_code=204)


@router.get("/export")
def export_board(
    service: Service,
    format: Annotated[Literal["csv", "md"], Query()] = "csv",
    admin_token: AdminToken = None,
) -> Response:
    board = service.admin_view(admin_token, consistent=True)
    content = to_csv(board) if format == "csv" else to_markdown(board)
    media_type, extension = EXPORT_TYPES[format]
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="flashpoll-board-{board.board_id}.{extension}"'
            )
        },
    )


@router.delete("", status_code=204)
def delete_board(service: Service, admin_token: AdminToken = None) -> Response:
    service.admin_delete(admin_token)
    return Response(status_code=204)
