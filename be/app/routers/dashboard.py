from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import Scope
from app.schemas.dashboard import Dashboard
from app.schemas.problems import DashboardProblems, ProblemReviewsParams
from app.schemas.review_selection import ReviewSelectionParams
from app.schemas.reviews import ReviewList
from app.services.dashboard import get_dashboard
from app.services.problems import build_problems
from app.services.reviews import list_reviews

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(scope: Scope, params: Annotated[ReviewSelectionParams, Query()]) -> Dashboard:
    """Показатели, недельный ряд и прогноз по общей выборке отзывов."""
    return get_dashboard(scope, params)


@router.post("/problems")
def dashboard_problems(
    scope: Scope, params: Annotated[ReviewSelectionParams, Query()]
) -> DashboardProblems:
    """Сформировать группы жалоб по общей выборке отзывов."""
    return build_problems(scope, params)


@router.post("/problems/reviews")
def problem_reviews(scope: Scope, params: ProblemReviewsParams) -> ReviewList:
    """Открыть исходные отзывы из выбранной группы."""
    return list_reviews(scope, params, review_ids=params.review_ids)
