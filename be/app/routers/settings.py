from fastapi import APIRouter

from app.deps import CurrentUser, DbSession
from app.schemas.settings import SettingsOut, SettingsUpdate
from app.services import settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("")
def get_settings(user: CurrentUser) -> SettingsOut:
    """Профиль и организация текущего пользователя."""
    return settings.get_settings(user)


@router.patch("")
def update_settings(data: SettingsUpdate, user: CurrentUser, db: DbSession) -> SettingsOut:
    """Сохранить переданные поля профиля и организации одной транзакцией."""
    return settings.update_settings(db, user, data)
