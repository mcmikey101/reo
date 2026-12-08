"""Запуск анализа собранных отзывов: python -m app.analyze_source <source_id>."""

import argparse
import logging
import sys
from uuid import UUID

import httpx

from app.clients.ml import SENTIMENT_TIMEOUT
from app.config import get_settings
from app.db import get_sessionmaker
from app.deps import get_current_user
from app.errors import NotFoundError
from app.scope import OrgScope
from app.services.sentiment import analyze_source


def main() -> int:
    parser = argparse.ArgumentParser(description="Проанализировать собранные отзывы источника")
    parser.add_argument("source_id", type=UUID, help="UUID из GET /sources")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    with get_sessionmaker()() as db:
        with db.begin():
            scope = OrgScope(db, get_current_user(db).organization_id)
        try:
            with httpx.Client(
                base_url=get_settings().ml_url, timeout=SENTIMENT_TIMEOUT, trust_env=False
            ) as client:
                summary = analyze_source(scope, args.source_id, client)
        except NotFoundError as exc:
            print(exc.message, file=sys.stderr)
            return 1

    print(
        f"Источник {args.source_id}: done={summary.done}, "
        f"skipped={summary.skipped}, error={summary.error}"
    )
    return int(summary.error > 0)


if __name__ == "__main__":
    raise SystemExit(main())
