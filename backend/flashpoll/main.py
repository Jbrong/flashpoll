from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .board_service import BoardService
from .board_store import BoardStore
from .config import Settings
from .errors import Forbidden, error_body, register_error_handlers
from .routes import admin, board_admin, boards, polls
from .security import origin_verified
from .service import PollService
from .store import PollStore

# Board responses CloudFront must never cache: everything except the public snapshot, which
# sets its own short max-age (docs/spec.md, 6.6).
NO_STORE_PREFIXES = ("/api/boards", "/api/admin/board")


def create_app(
    settings: Settings | None = None,
    store: PollStore | None = None,
    board_store: BoardStore | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="Flashpoll API", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.settings = settings
    app.state.service = PollService(store or PollStore(settings), settings)
    app.state.board_service = BoardService(board_store or BoardStore(settings), settings)

    @app.middleware("http")
    async def board_cache_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(NO_STORE_PREFIXES):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.middleware("http")
    async def require_origin_secret(request: Request, call_next):
        # In AWS only CloudFront knows this secret, so the API can't be called around it
        # (which would also let callers forge the client IP header).
        if not origin_verified(
            request.headers.get("x-origin-verify"), settings.origin_verify_secret
        ):
            denied = Forbidden()
            return JSONResponse(error_body(denied.code, denied.message), status_code=denied.status)
        return await call_next(request)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Content-Type", "X-Admin-Token", "X-Voter-Token"],
        )

    register_error_handlers(app)
    app.include_router(polls.router)
    app.include_router(admin.router)
    app.include_router(boards.router)
    app.include_router(board_admin.router)

    @app.get("/api/health", tags=["health"])
    def health() -> dict:
        return {"status": "ok"}

    return app
