from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import Scope
from app.schemas.reviews import ReviewList, ReviewListParams
from app.services.reviews import list_reviews

router = APIRouter(prefix="/reviews", tags=["reviews"])


@router.get("")
def reviews(scope: Scope, params: Annotated[ReviewListParams, Query()]) -> ReviewList:
    """Исходные отзывы по общей выборке и дополнительным фильтрам."""
    return list_reviews(scope, params)
