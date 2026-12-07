"""Снять выборку отзывов 2ГИС для одной точки RocketData (REO-41)."""

import argparse
import csv
import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime
from functools import partial
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

REVIEWS_PATH = "/public/v4/reviews/"
API_HOST = "api.rocketdata.io"
CATALOG_ID = 2
CSV_FIELDS = ("date", "text", "rating", "external_id", "url", "dedup_key", "rocketdata_id")


@dataclass(frozen=True)
class Review:
    date: date
    text: str | None
    rating: float | None
    external_id: str | None
    url: str | None
    dedup_key: str
    rocketdata_id: int


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_page(token: str, params: dict[str, str | int]) -> dict:
    request = Request(
        f"https://{API_HOST}{REVIEWS_PATH}?{urlencode(params)}",
        headers={"Authorization": f"Token {token}", "Accept": "application/json"},
    )
    with build_opener(NoRedirects()).open(request, timeout=20) as response:
        return json.load(response)


def read_cursor(value: object) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("RocketData вернул некорректный next")
    link = urlsplit(value)
    if not (link.scheme or link.netloc or link.query or value.startswith(("/", "?"))):
        return value
    if (
        (link.scheme and link.scheme != "https")
        or (link.netloc and link.netloc != API_HOST)
        or (link.path and link.path != REVIEWS_PATH)
    ):
        raise ValueError("RocketData вернул next за пределами эндпоинта отзывов")
    cursors = parse_qs(link.query).get("cursor", [])
    if len(cursors) != 1:
        raise ValueError("Ссылка next должна содержать один курсор")
    return cursors[0]


def normalize_review(item: dict, timezone: ZoneInfo) -> Review:
    timestamp = item.get("created_in_catalog")
    if not isinstance(timestamp, str):
        raise ValueError("нет даты публикации")
    try:
        published = datetime.fromisoformat(timestamp)
    except ValueError as exc:
        raise ValueError("некорректная дата публикации") from exc
    if published.tzinfo is None:
        raise ValueError("дата без смещения от UTC")
    review_date = published.astimezone(timezone).date()

    text = item.get("comment")
    if text is not None:
        if not isinstance(text, str) or "\x00" in text:
            raise ValueError("некорректный текст")
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip() or None
    rating = item.get("rating")
    if rating is not None:
        if type(rating) not in (int, float) or not 1 <= rating <= 5:
            raise ValueError("оценка вне шкалы 1–5")
        rating = float(rating)
    if text is None and rating is None:
        raise ValueError("нет текста и оценки")

    origin_id = item.get("origin_id")
    if origin_id is not None:
        if not isinstance(origin_id, str) or "\x00" in origin_id:
            raise ValueError("некорректный origin_id")
        origin_id = origin_id.strip() or None
        if origin_id and len(origin_id) > 255:
            raise ValueError("origin_id длиннее 255 символов")
    rocketdata_id = item.get("id")
    if type(rocketdata_id) is not int or rocketdata_id <= 0:
        raise ValueError("некорректный ID RocketData")
    origin_url = item.get("origin_url")
    url = origin_url.strip() if isinstance(origin_url, str) else ""
    if url:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or "\x00" in url:
            url = ""

    identity = ["external_id", origin_id] if origin_id else [review_date.isoformat(), text, rating]
    payload = json.dumps(identity, ensure_ascii=False, separators=(",", ":"))
    key = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return Review(review_date, text, rating, origin_id, url or None, key, rocketdata_id)


def collect_reviews(
    read_page: Callable[[dict[str, str | int]], dict], company_id: int, per_page: int
) -> tuple[list[Review], dict]:
    timezone = ZoneInfo("Europe/Moscow")
    params: dict[str, str | int] = {
        "company_ids": company_id,
        "catalog_ids": CATALOG_ID,
        "target": "company",
        "in_trash": "false",
        "is_hidden": "false",
        "per_page": per_page,
    }
    seen_cursors: set[str] = set()
    unique: dict[str, Review] = {}
    rejected: Counter[str] = Counter()
    pages = received = duplicates = hidden_or_deleted = 0
    while True:
        page = read_page(params)
        if not isinstance(page, dict) or not isinstance(page.get("results"), list):
            raise ValueError("Ответ RocketData должен содержать список results")
        if "next" not in page:
            raise ValueError("В ответе RocketData отсутствует next")
        pages += 1
        for item in page["results"]:
            received += 1
            company = item.get("company") if isinstance(item, dict) else None
            if (
                not isinstance(company, dict)
                or company.get("id") != company_id
                or item.get("catalog_id") != CATALOG_ID
            ):
                raise ValueError("В ответе есть запись за пределами указанной точки и каталога")
            if item.get("is_hidden") or item.get("deleted_at"):
                hidden_or_deleted += 1
                continue
            try:
                review = normalize_review(item, timezone)
            except ValueError as exc:
                rejected[str(exc)] += 1
                continue
            if review.dedup_key in unique:
                duplicates += 1
            else:
                unique[review.dedup_key] = review
        cursor = read_cursor(page["next"])
        if cursor is None:
            break
        if cursor in seen_cursors:
            raise ValueError("RocketData повторил курсор пагинации")
        seen_cursors.add(cursor)
        params["cursor"] = cursor

    reviews = list(unique.values())
    first = min((review.date for review in reviews), default=None)
    last = max((review.date for review in reviews), default=None)
    summary = {
        "pages": pages,
        "received": received,
        "unique": len(reviews),
        "duplicates": duplicates,
        "hidden_or_deleted": hidden_or_deleted,
        "rejected": dict(rejected),
        "without_origin_id": sum(review.external_id is None for review in reviews),
        "without_url": sum(review.url is None for review in reviews),
        "without_text": sum(review.text is None for review in reviews),
        "without_rating": sum(review.rating is None for review in reviews),
        "oldest_date": first.isoformat() if first else None,
        "newest_date": last.isoformat() if last else None,
        "history_days": (last - first).days + 1 if first and last else None,
    }
    return reviews, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--company-id", type=int, required=True, help="ID точки в RocketData")
    parser.add_argument("--per-page", type=int, default=50, help="число записей на странице")
    parser.add_argument("--output", type=Path, help="путь к новому CSV с отзывами")
    args = parser.parse_args()
    if args.company_id <= 0 or args.per_page <= 0:
        parser.error("company-id и per-page должны быть положительными")
    token = os.environ.get("ROCKETDATA_TOKEN", "").strip()
    if not token:
        parser.error("задайте переменную окружения ROCKETDATA_TOKEN")
    try:
        reviews, summary = collect_reviews(
            partial(fetch_page, token), args.company_id, args.per_page
        )
    except HTTPError as exc:
        parser.exit(1, f"RocketData вернул HTTP {exc.code}\n")
    except (URLError, TimeoutError):
        parser.exit(1, "Не удалось подключиться к RocketData или истёк таймаут\n")
    except ZoneInfoNotFoundError:
        parser.exit(1, "Для Europe/Moscow установите пакет tzdata\n")
    except ValueError as exc:
        parser.exit(1, f"Некорректный ответ RocketData: {exc}\n")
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
