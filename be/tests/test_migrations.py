"""Миграции Alembic на настоящем PostgreSQL + pgvector.

Нужна отдельная пустая БД: тесты откатывают схему до нуля.
Запуск: TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/reo_test pytest
Без TEST_DATABASE_URL тесты пропускаются (фикстуры database_url и alembic_config — conftest.py).
"""

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import Base


@pytest.fixture(scope="module")
def engine(database_url: str, alembic_config: Config) -> Iterator[Engine]:
    engine = create_engine(database_url)
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    yield engine
    command.downgrade(alembic_config, "base")
    engine.dispose()


def test_vector_extension_installed(engine: Engine) -> None:
    with engine.connect() as connection:
        installed = connection.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
    assert installed == 1


def test_tables_created(engine: Engine) -> None:
    tables = set(inspect(engine).get_table_names())
    assert set(Base.metadata.tables) | {"alembic_version"} == tables


def test_models_match_migrations(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        diff = compare_metadata(context, Base.metadata)
    assert diff == []


def test_delete_organization_cascades(engine: Engine) -> None:
    with engine.begin() as connection:
        org_id = connection.scalar(
            text("INSERT INTO organizations (name) VALUES ('Кофейня') RETURNING id")
        )
        connection.execute(
            text("INSERT INTO points (organization_id, name, address) VALUES (:o, 'Центр', 'ул')"),
            {"o": org_id},
        )
        connection.execute(
            text("INSERT INTO users (organization_id, email, name) VALUES (:o, 'a@b.ru', 'Аня')"),
            {"o": org_id},
        )
        connection.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": org_id})
        points = connection.scalar(text("SELECT count(*) FROM points"))
        users = connection.scalar(text("SELECT count(*) FROM users"))
    assert (points, users) == (0, 0)


def test_user_email_unique_ignoring_case(engine: Engine) -> None:
    with engine.connect() as connection:
        org_id = connection.scalar(
            text("INSERT INTO organizations (name) VALUES ('Сеть') RETURNING id")
        )
        insert = text("INSERT INTO users (organization_id, email, name) VALUES (:o, :e, 'Имя')")
        connection.execute(insert, {"o": org_id, "e": "user@example.com"})
        with pytest.raises(IntegrityError):
            connection.execute(insert, {"o": org_id, "e": "User@Example.com"})
        connection.rollback()


def test_downgrade_and_upgrade_again(engine: Engine, alembic_config: Config) -> None:
    command.downgrade(alembic_config, "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    command.upgrade(alembic_config, "head")
    assert set(Base.metadata.tables) | {"alembic_version"} == set(inspect(engine).get_table_names())


def test_csv_migration_roundtrip_preserves_existing_points(engine, alembic_config):
    with engine.begin() as connection:
        org_id = connection.scalar(
            text("INSERT INTO organizations (name) VALUES ('До CSV-импорта') RETURNING id")
        )
        point_id = connection.scalar(
            text(
                "INSERT INTO points (organization_id, name, address) "
                "VALUES (:org, 'Точка', 'Адрес') RETURNING id"
            ),
            {"org": org_id},
        )
    try:
        command.downgrade(alembic_config, "d638154a4752")
        assert set(inspect(engine).get_table_names()) == {
            "alembic_version",
            "organizations",
            "users",
            "points",
        }
        with engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT id FROM points WHERE id = :id"), {"id": point_id})
                == point_id
            )
        command.upgrade(alembic_config, "head")
        test_models_match_migrations(engine)
    finally:
        command.upgrade(alembic_config, "head")
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": org_id})


def test_auth_upgrade_preserves_users(engine, alembic_config):
    command.downgrade(alembic_config, "abdc149f5bc6")
    with engine.begin() as conn:
        org = conn.scalar(text("INSERT INTO organizations (name) VALUES ('Кафе') RETURNING id"))
        user = conn.scalar(
            text(
                "INSERT INTO users (organization_id, name, email) "
                "VALUES (:org, 'Анна', 'anna@example.org') RETURNING id"
            ),
            {"org": org},
        )
    try:
        command.upgrade(alembic_config, "head")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT organization_id, password_hash FROM users WHERE id=:id"), {"id": user}
            ).one()
            assert tuple(row) == (org, None)
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM organizations WHERE id=:id"), {"id": org})
