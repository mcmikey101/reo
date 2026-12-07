from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import Scope
from app.schemas.dashboard import Dashboard
from app.schemas.review_selection import ReviewSelectionParams
from app.services.dashboard import get_dashboard

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(scope: Scope, params: Annotated[ReviewSelectionParams, Query()]) -> Dashboard:
    """Показатели, недельный ряд и прогноз по общей выборке отзывов."""
    return get_dashboard(scope, params)
