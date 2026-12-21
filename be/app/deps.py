from typing import Annotated

from fastapi import Cookie, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.scope import OrgScope
from app.services import auth

DbSession = Annotated[Session, Depends(get_db)]
SESSION_COOKIE = "reo_session"
SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]


def get_current_user(db: DbSession, token: SessionCookie = None) -> User:
    return auth.current_user(db, token)


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_scope(user: CurrentUser, db: DbSession) -> OrgScope:
    """Доступ к данным организации текущего пользователя. Сессия — та же, что у запроса."""
    return OrgScope(db, user.organization_id)


Scope = Annotated[OrgScope, Depends(get_scope)]
