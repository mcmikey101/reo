from fastapi import APIRouter, Response

from app.config import get_settings
from app.deps import SESSION_COOKIE, CurrentUser, DbSession, SessionCookie
from app.schemas.auth import Account, Login, Register
from app.services import auth

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=201)
def register(data: Register, db: DbSession) -> Account:
    return Account.model_validate(auth.register(db, data))


@router.post("/login")
def login(data: Login, db: DbSession, response: Response, token: SessionCookie = None) -> Account:
    user, new_token = auth.login(db, data, token)
    response.set_cookie(
        SESSION_COOKIE,
        new_token,
        max_age=int(auth.SESSION_TTL.total_seconds()),
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="lax",
    )
    return Account.model_validate(user)


@router.get("/me")
def me(user: CurrentUser) -> Account:
    return Account.model_validate(user)


@router.post("/logout", status_code=204)
def logout(db: DbSession, token: SessionCookie = None) -> Response:
    auth.logout(db, token)
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=get_settings().cookie_secure)
    return response
