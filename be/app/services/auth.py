import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import AuthSession, Organization, User
from app.schemas.auth import Login, Register

SESSION_TTL = timedelta(days=7)
hasher = PasswordHasher()
# Для неизвестного email выполняем ту же проверку Argon2.
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(32))


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"
    message = "Войдите в аккаунт"


class InvalidCredentials(Unauthorized):
    code = "invalid_credentials"
    message = "Неверный email или пароль"


class EmailTaken(AppError):
    status_code = 409
    code = "email_already_exists"
    message = "Этот email уже зарегистрирован"


def register(db: Session, data: Register) -> User:
    user = User(
        name=data.name,
        email=data.email,
        password_hash=hasher.hash(data.password.get_secret_value()),
        organization=Organization(name=data.organization_name),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if exc.orig.diag.constraint_name == "uq_users_email_lower":
            raise EmailTaken() from exc
        raise
    return user


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(db: Session, data: Login, previous: str | None) -> tuple[User, str]:
    user = db.scalar(select(User).where(func.lower(User.email) == data.email))
    stored = user.password_hash if user else None
    try:
        hasher.verify(stored or DUMMY_HASH, data.password.get_secret_value())
    except VerifyMismatchError as exc:
        raise InvalidCredentials() from exc
    if not user or not stored:
        raise InvalidCredentials()
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= func.now()))
    if previous:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == _digest(previous)))
    token = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            user_id=user.id, token_hash=_digest(token), expires_at=datetime.now(UTC) + SESSION_TTL
        )
    )
    db.commit()
    return user, token


def current_user(db: Session, token: str | None) -> User:
    if not token:
        raise Unauthorized()
    user = db.scalar(
        select(User)
        .join(AuthSession)
        .where(AuthSession.token_hash == _digest(token), AuthSession.expires_at > func.now())
    )
    if user is None:
        raise Unauthorized()
    return user


def logout(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == _digest(token)))
        db.commit()
