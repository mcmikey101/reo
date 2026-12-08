"""Клиент публичной карточки отзывов Яндекс Карт."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAPS_HOSTS = {"yandex.ru", "yandex.com"}
CARD_PATH = re.compile(r"(/maps/org/(?:[^/]+/)?([0-9]+))(?:/reviews)?/?")
SHORT_PATH = re.compile(r"/maps/-/[A-Za-z0-9_-]+/?")
MAX_SHORT_REDIRECTS = 5
VISIBLE_REVIEW_LIMIT = 600
MAX_PAGE_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class Review:
    date: date
    text: str | None
    rating: float | None
    external_id: str
    url: str | None
    dedup_key: str
    source_updated_at: str


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ReviewState(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_state = False
        self.fragments: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.in_state = "state-view" in (dict(attrs).get("class") or "").split()

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_state = False

    def handle_data(self, data):
        if self.in_state:
            self.fragments.append(data)


def parse_card_url(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    card = CARD_PATH.fullmatch(parts.path)
    if parts.scheme != "https" or parts.netloc not in MAPS_HOSTS or not card:
        raise ValueError("нужна полная HTTPS-ссылка на организацию в yandex.ru или yandex.com")
    return f"https://{parts.netloc}{card[1]}/reviews/", card[2]


def read_short_redirect(url: str) -> str:
    try:
        with build_opener(NoRedirects()).open(url, timeout=20):
            raise ValueError("короткая ссылка не перенаправляет на карточку")
    except HTTPError as exc:
        with exc:
            if exc.code not in (301, 302, 303, 307, 308):
                raise
            location = exc.headers.get("Location")
            if not location:
                raise ValueError("в перенаправлении короткой ссылки нет адреса") from exc
    return urljoin(url, location)


def normalize_source_url(url: str) -> str:
    """Проверить форму ссылки до подключения; короткая раскрывается в фоне."""
    parts = urlsplit(url.strip())
    if parts.scheme == "https" and parts.netloc in MAPS_HOSTS and SHORT_PATH.fullmatch(parts.path):
        return f"https://{parts.netloc}{parts.path}"
    return parse_card_url(url.strip())[0]


def resolve_card_url(url: str) -> tuple[str, str]:
    for redirect_count in range(MAX_SHORT_REDIRECTS + 1):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in MAPS_HOSTS:
            raise ValueError("ссылка должна вести на yandex.ru или yandex.com по HTTPS")
        if not SHORT_PATH.fullmatch(parts.path):
            return parse_card_url(url)
        if redirect_count == MAX_SHORT_REDIRECTS:
            break
        url = read_short_redirect(f"https://{parts.netloc}{parts.path}")
    raise ValueError("слишком много перенаправлений по короткой ссылке")


def fetch_html(card_url: str, page_number: int) -> str:
    query = urlencode({"page": page_number})
    with build_opener(NoRedirects()).open(f"{card_url}?{query}", timeout=20) as response:
        body = response.read(MAX_PAGE_BYTES + 1)
    if len(body) > MAX_PAGE_BYTES:
        raise ValueError("страница Яндекс Карт превышает допустимый размер")
    return body.decode("utf-8")


def read_review_page(html: str, business_id: str) -> tuple[list[dict], dict]:
    parser = ReviewState()
    parser.feed(html)
    if not parser.fragments:
        raise ValueError("в HTML Яндекс Карт отсутствует блок state-view")
    try:
        state = json.loads("".join(parser.fragments))
        item = state["stack"][0]["results"]["items"][0]
    except (ValueError, IndexError, KeyError, TypeError) as exc:
        raise ValueError("не удалось прочитать данные карточки Яндекс Карт") from exc
    if not isinstance(item, dict) or str(item.get("id")) != business_id:
        raise ValueError("в ответе получена карточка другой точки")
    result = item.get("reviewResults")
    rating_data = item.get("ratingData")
    if result is None and isinstance(rating_data, dict) and rating_data.get("reviewCount") == 0:
        return [], {"offset": 0, "page": 1, "totalPages": 0, "count": 0}
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("reviews"), list)
        or not isinstance(result.get("params"), dict)
    ):
        raise ValueError("в карточке отсутствует выдача отзывов reviewResults")
    return result["reviews"], result["params"]


def normalize_review(item: dict, timezone: ZoneInfo, review_page_url: str) -> Review:
    updated_at = item.get("updatedTime")
    if not isinstance(updated_at, str):
        raise ValueError("нет времени отзыва")
    try:
        updated = datetime.fromisoformat(updated_at)
    except ValueError as exc:
        raise ValueError("некорректное время отзыва") from exc
    if updated.tzinfo is None:
        raise ValueError("время отзыва без смещения от UTC")

    text = item.get("text")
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

    external_id = item.get("reviewId")
    if (
        not isinstance(external_id, str)
        or not external_id.strip()
        or len(external_id) > 255
        or "\x00" in external_id
    ):
        raise ValueError("отсутствует или некорректен reviewId")
    author = item.get("author")
    public_id = author.get("publicId") if isinstance(author, dict) else None
    url = None
    if isinstance(public_id, str) and re.fullmatch(r"[A-Za-z0-9_-]+", public_id):
        query = urlencode({"reviews[publicId]": public_id, "utm_source": "review"})
        url = f"{review_page_url}?{query}"
    payload = json.dumps(["external_id", external_id], ensure_ascii=False, separators=(",", ":"))
    key = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return Review(
        updated.astimezone(timezone).date(), text, rating, external_id, url, key, updated_at
    )


def collect_reviews(read_html: Callable[[int], str], card_url: str) -> tuple[list[Review], dict]:
    card_url, business_id = parse_card_url(card_url)
    review_page_url = f"https://{urlsplit(card_url).netloc}/maps/org/{business_id}/reviews"
    timezone = ZoneInfo("Europe/Moscow")
    unique: dict[str, Review] = {}
    rejected: Counter[str] = Counter()
    page_number, received, duplicates = 1, 0, 0
    while True:
        try:
            rows, params = read_review_page(read_html(page_number), business_id)
        except ValueError as exc:
            raise ValueError(f"страница {page_number}: {exc}") from exc
        if (
            params.get("page") != page_number
            or params.get("offset") != received
            or type(params.get("totalPages")) is not int
            or params["totalPages"] < 0
            or type(params.get("count")) is not int
            or params["count"] < 0
            or (not rows and params["count"] and received < params["count"])
            or (not rows and page_number < params["totalPages"])
        ):
            raise ValueError(f"некорректная пагинация на странице {page_number}")
        rows = rows[: VISIBLE_REVIEW_LIMIT - received]
        received += len(rows)
        for item in rows:
            if not isinstance(item, dict) or str(item.get("businessId")) != business_id:
                raise ValueError(f"на странице {page_number} получен отзыв другой точки")
            try:
                review = normalize_review(item, timezone, review_page_url)
            except ValueError as exc:
                rejected[str(exc)] += 1
                continue
            if review.external_id in unique:
                duplicates += 1
            else:
                unique[review.external_id] = review
        if page_number >= params["totalPages"] or received >= VISIBLE_REVIEW_LIMIT:
            break
        page_number += 1

    reviews = list(unique.values())
    first = min((review.date for review in reviews), default=None)
    last = max((review.date for review in reviews), default=None)
    summary = {
        "business_id": business_id,
        "source_url": card_url,
        "pages": page_number,
        "reported_count": params["count"],
        "received": received,
        "unique": len(reviews),
        "duplicates": duplicates,
        "rejected": dict(rejected),
        "without_text": sum(review.text is None for review in reviews),
        "without_rating": sum(review.rating is None for review in reviews),
        "limited_to_600": received >= VISIBLE_REVIEW_LIMIT and received < params["count"],
        "oldest_date": first.isoformat() if first else None,
        "newest_date": last.isoformat() if last else None,
        "history_days": (last - first).days + 1 if first and last else None,
    }
    return reviews, summary


class CollectionError(Exception):
    """Ошибка площадки, которую можно показать в статусе источника."""


def download_reviews(url: str, *, before_page: Callable[[], object]) -> tuple[str, list[Review]]:
    try:
        card_url, _ = resolve_card_url(url)

        def read_page(page: int) -> str:
            before_page()
            return fetch_html(card_url, page)

        reviews, summary = collect_reviews(read_page, card_url)
    except HTTPError as exc:
        exc.close()
        raise CollectionError(f"Яндекс Карты вернули HTTP {exc.code}") from exc
    except (URLError, TimeoutError) as exc:
        raise CollectionError("Не удалось подключиться к Яндекс Картам или истёк таймаут") from exc
    except ZoneInfoNotFoundError as exc:
        raise CollectionError("На сервере отсутствуют данные часового пояса Europe/Moscow") from exc
    except ValueError as exc:
        raise CollectionError(str(exc)) from exc
    if summary["reported_count"] and not reviews:
        raise CollectionError("В карточке не получено ни одного корректного отзыва")
    return card_url, reviews
