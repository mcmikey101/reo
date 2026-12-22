from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.deps import Scope
from app.schemas.dashboard import Dashboard
from app.schemas.problems import DashboardProblems, ProblemReviewsParams
from app.schemas.review_selection import ReviewSelectionParams
from app.schemas.reviews import ReviewList
from app.services.dashboard import get_dashboard
from app.services.dashboard_export import export_dashboard
from app.services.problems import build_problems
from app.services.reviews import list_reviews

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("")
def dashboard(scope: Scope, params: Annotated[ReviewSelectionParams, Query()]) -> Dashboard:
    """Показатели, недельный ряд и прогноз по общей выборке отзывов."""
    return get_dashboard(scope, params)


@router.get(
    "/export.xlsx",
    response_class=Response,
    responses={
        200: {"content": {XLSX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def dashboard_export(scope: Scope, params: Annotated[ReviewSelectionParams, Query()]) -> Response:
    """Скачать XLSX по общей выборке отзывов."""
    selection = params.resolve_selection()
    filename = (
        f"reo-analysis-{selection.date_from.isoformat()}_{selection.date_to.isoformat()}.xlsx"
    )
    return Response(
        export_dashboard(scope, selection),
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/problems")
def dashboard_problems(
    scope: Scope, params: Annotated[ReviewSelectionParams, Query()]
) -> DashboardProblems:
    """Сформировать группы жалоб по общей выборке отзывов."""
    return build_problems(scope, params.resolve_selection())


@router.post("/problems/reviews")
def problem_reviews(scope: Scope, params: ProblemReviewsParams) -> ReviewList:
    """Открыть исходные отзывы из выбранной группы."""
    return list_reviews(scope, params, review_ids=params.review_ids)
