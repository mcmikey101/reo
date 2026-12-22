from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.errors import AppError, register_error_handlers
from app.routers import auth, dashboard, health, imports, points, reviews, sources, summary
from app.routers import settings as settings_routes


class ForbiddenOrigin(AppError):
    status_code = 403
    code = "forbidden_origin"
    message = "Источник запроса запрещён"


async def check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if request.method in {"GET", "HEAD", "OPTIONS"} or origin is None:
        return
    same_origin = str(request.base_url).rstrip("/")
    if origin != same_origin and origin not in get_settings().cors_origins:
        raise ForbiddenOrigin()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="reo API", version="0.1.0", dependencies=[Depends(check_origin)])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )
    register_error_handlers(app)
    app.include_router(auth.router)
    app.include_router(dashboard.router)
    app.include_router(health.router)
    app.include_router(imports.router)
    app.include_router(points.router)
    app.include_router(reviews.router)
    app.include_router(settings_routes.router)
    app.include_router(sources.router)
    app.include_router(summary.router)
    return app


app = create_app()
