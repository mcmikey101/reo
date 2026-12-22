from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.deps import Scope
from app.schemas.review_selection import ReviewSelectionParams
from app.schemas.summary import ReviewSummary, SummaryExport
from app.services.summary import build_summary
from app.services.summary_export import export_summary

router = APIRouter(prefix="/summary", tags=["summary"])


@router.post("")
def summary(scope: Scope, params: Annotated[ReviewSelectionParams, Query()]) -> ReviewSummary:
    """Сформировать сводку по общей выборке отзывов."""
    return build_summary(scope, params)


@router.post(
    "/export.pdf",
    response_class=Response,
    responses={
        200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def summary_export(scope: Scope, data: SummaryExport) -> Response:
    """Скачать PDF показанной сводки без повторной суммаризации."""
    filename = f"reo-summary-{data.filters.date_from}_{data.filters.date_to}.pdf"
    return Response(
        export_summary(scope, data),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
