from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import Scope
from app.schemas.review_selection import ReviewSelectionParams
from app.schemas.summary import ReviewSummary
from app.services.summary import build_summary

router = APIRouter(prefix="/summary", tags=["summary"])


@router.post("")
def summary(scope: Scope, params: Annotated[ReviewSelectionParams, Query()]) -> ReviewSummary:
    """Сформировать сводку по общей выборке отзывов."""
    return build_summary(scope, params)
