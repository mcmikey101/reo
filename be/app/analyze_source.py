"""Запуск анализа собранных отзывов: python -m app.analyze_source <source_id>."""

import argparse
import logging
import sys
from uuid import UUID

from app.db import get_sessionmaker
from app.errors import AppError
from app.scope import OrgScope
from app.seed import DEMO_ORG_ID
from app.services.sentiment import get_source_sentiment_summary
from app.services.sources import run_source_analysis, start_source_analysis


def main() -> int:
    parser = argparse.ArgumentParser(description="Проанализировать собранные отзывы источника")
    parser.add_argument("source_id", type=UUID, help="UUID из GET /sources")
    parser.add_argument("--organization-id", type=UUID, default=DEMO_ORG_ID)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    with get_sessionmaker()() as db:
        scope = OrgScope(db, args.organization_id)
        try:
            source, run_id = start_source_analysis(scope, args.source_id)
            if run_id is None:
                if source.analysis is not None and source.analysis.status == "running":
                    print("Анализ источника уже выполняется", file=sys.stderr)
                    return 1
                summary = get_source_sentiment_summary(scope, args.source_id)
        except AppError as exc:
            print(exc.message, file=sys.stderr)
            return 1

    if run_id is not None:
        summary = run_source_analysis(scope.organization_id, args.source_id, run_id)
    if summary is None:
        print("Не удалось завершить анализ источника", file=sys.stderr)
        return 1

    print(
        f"Источник {args.source_id}: done={summary.done}, "
        f"skipped={summary.skipped}, error={summary.error}"
    )
    return int(summary.error > 0)


if __name__ == "__main__":
    raise SystemExit(main())
