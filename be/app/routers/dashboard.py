from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import Scope
from app.schemas.dashboard import Dashboard, DashboardParams
from app.services.dashboard import get_dashboard

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(scope: Scope, params: Annotated[DashboardParams, Query()]) -> Dashboard:
    """Показатели и недельный ряд по общей выборке отзывов."""
    return get_dashboard(scope, params)
