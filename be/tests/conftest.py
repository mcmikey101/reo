import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db, get_engine, get_sessionmaker
from app.deps import get_current_user
from app.main import create_app
from app.models import User
from app.seed import DEMO_ORG_ID, seed

BE_DIR = Path(__file__).resolve().parent.parent

# Порты, на которых гарантированно никто не слушает: соединение отклоняется сразу
UNREACHABLE_DB_URL = "postgresql://user:pass@127.0.0.1:1/reo"
UNREACHABLE_ML_URL = "http://127.0.0.1:9"


def clear_caches() -> None:
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch):
    """Задаёт переменные окружения и сбрасывает кэш настроек и engine."""

    def set_env(**values: str | None) -> None:
        for name, value in values.items():
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        clear_caches()

    set_env(DATABASE_URL=UNREACHABLE_DB_URL, ML_URL=UNREACHABLE_ML_URL)
    yield set_env
    clear_caches()


@pytest.fixture
def client(env) -> TestClient:
    return TestClient(create_app())


# Тесты на настоящем PostgreSQL + pgvector. Нужна отдельная БД: тесты миграций удаляют
# все таблицы. Без TEST_DATABASE_URL тесты, которым нужна БД, пропускаются.


@pytest.fixture(scope="session")
def database_url() -> str:
    raw_url = os.environ.get("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL не задан")
    # Та же нормализация строки, что и у приложения: postgresql:// → postgresql+psycopg://
    return Settings(database_url=raw_url).database_url


@pytest.fixture(scope="session")
def alembic_config(database_url: str) -> Config:
    config = Config(str(BE_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BE_DIR / "alembic"))
    config.attributes["database_url"] = database_url
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture(scope="module")
def review_engine(database_url: str, alembic_config: Config) -> Iterator[Engine]:
    command.upgrade(alembic_config, "head")
    engine = create_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def review_db(review_engine: Engine) -> Iterator[Session]:
    with review_engine.connect() as connection:
        transaction = connection.begin()
        with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
            seed(session)
            session.commit()
            yield session
        transaction.rollback()


@pytest.fixture
def review_api(env, review_db: Session) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: User(organization_id=DEMO_ORG_ID)
    app.dependency_overrides[get_db] = lambda: review_db
    with TestClient(app) as client:
        yield client


@pytest.fixture
def api(env, review_db):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: review_db
    with TestClient(app) as client:
        yield client
