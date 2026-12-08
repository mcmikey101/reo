from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.errors import register_error_handlers
from app.routers import dashboard, health, imports, points, reviews, sources


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="reo API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)
    app.include_router(dashboard.router)
    app.include_router(health.router)
    app.include_router(imports.router)
    app.include_router(points.router)
    app.include_router(reviews.router)
    app.include_router(sources.router)
    return app


app = create_app()
