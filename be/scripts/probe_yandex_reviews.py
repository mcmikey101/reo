"""Выгрузить отзывы одной точки Яндекс Карт без API-ключа (REO-41)."""

import argparse
import csv
import json
import sys
from dataclasses import asdict
from functools import partial
from pathlib import Path
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfoNotFoundError

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.clients.yandex_maps import collect_reviews, fetch_html, resolve_card_url  # noqa: E402

CSV_FIELDS = ("date", "text", "rating", "external_id", "url", "dedup_key", "source_updated_at")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="полная или короткая ссылка на карточку Яндекс Карт")
    parser.add_argument("--output", type=Path, help="путь к новому CSV с отзывами")
    args = parser.parse_args()
    try:
        card_url, _ = resolve_card_url(args.url)
        reviews, summary = collect_reviews(partial(fetch_html, card_url), card_url)
    except HTTPError as exc:
        parser.exit(1, f"Яндекс Карты вернули HTTP {exc.code}\n")
    except (URLError, TimeoutError):
        parser.exit(1, "Не удалось подключиться к Яндекс Картам или истёк таймаут\n")
    except ZoneInfoNotFoundError:
        parser.exit(1, "Для Europe/Moscow установите пакет tzdata\n")
    except ValueError as exc:
        parser.exit(1, f"Выгрузка остановлена: {exc}\n")
    if args.output is not None:
        try:
            with args.output.open("x", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
                writer.writeheader()
                writer.writerows(asdict(review) for review in reviews)
        except OSError as exc:
            parser.exit(1, f"Не удалось записать CSV: {exc}\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
