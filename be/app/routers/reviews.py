from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.deps import Scope
from app.schemas.reviews import ReviewList, ReviewListParams, ReviewOut
from app.services.reviews import get_review, list_reviews

router = APIRouter(prefix="/reviews", tags=["reviews"])


@router.get("")
def reviews(scope: Scope, params: Annotated[ReviewListParams, Query()]) -> ReviewList:
    """Исходные отзывы по общей выборке и дополнительным фильтрам."""
    return list_reviews(scope, params)


@router.get("/{review_id}")
def review(scope: Scope, review_id: UUID) -> ReviewOut:
    """Исходный отзыв текущей организации по ID."""
    return get_review(scope, review_id)
