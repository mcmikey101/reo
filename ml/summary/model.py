"""Тезисы с проверяемыми источниками. Тональность и количество отзывов считаются до генерации."""

import logging
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from summary import generator

logger = logging.getLogger("reo_ml")
Label = Literal["positive", "neutral", "negative"]
MAX_TOPICS = 3
MAX_FRAGMENTS = 6
MAX_QUOTE = 320
_BREAK = re.compile(r"(?<=[.!?…])\s+|[\r\n;]+|,\s*(?:но|зато|однако|а вот)\s+", re.IGNORECASE)
_WORD = re.compile(r"[^\W_]+")
_STOP = set("что как это очень здесь уже еще было были просто мне нам для все всегда".split())


@dataclass(frozen=True)
class Review:
    id: str
    text: str | None
    label: Label | None = None


@dataclass(frozen=True)
class Quote:
    review_id: str
    text: str


@dataclass(frozen=True)
class Point:
    text: str
    method: Literal["generated", "extractive"]
    review_count: int
    quotes: list[Quote]


@dataclass(frozen=True)
class Summary:
    status: Literal["ok", "insufficient_data"]
    reason: Literal["no_text_reviews"] | None
    model_version: str
    text_count: int
    excluded_count: int
    small_sample: bool
    conclusion: str
    praise: list[Point]
    complaints: list[Point]


def _fragments(review: Review) -> list[Quote]:
    # Нарезаем оригинал до нормализации, оставляя пробелы и пунктуацию внутри цитаты.
    fragments = []
    for part in _BREAK.split(review.text or ""):
        part = part.strip()
        if not part:
            continue
        if len(part) > MAX_QUOTE:
            boundary = part.rfind(" ", MAX_QUOTE // 2, MAX_QUOTE)
            part = part[: boundary if boundary > 0 else MAX_QUOTE].rstrip()
        fragments.append(Quote(review.id, part))
        if len(fragments) == MAX_FRAGMENTS:
            break
    return fragments


def _terms(text: str) -> list[str]:
    words = _WORD.findall(text.casefold().replace("ё", "е"))
    return [w[:6] for w in words if len(w) >= 3 and w not in _STOP]


def _topics(quotes: list[Quote]) -> list[list[Quote]]:
    """Выбираем частые темы по общим парам слов. У каждого ID один голос за тему."""
    candidates = defaultdict(dict)
    for quote in quotes:
        terms = _terms(quote.text)
        # Учитываем соседние слова в обоих порядках. Число пар линейно по длине текста.
        keys = [tuple(sorted(pair)) for pair in pairwise(terms)]
        for key in keys or [tuple(terms) or (quote.text.casefold(),)]:
            candidates[key].setdefault(quote.review_id, quote)

    topics = []
    used = set()
    for _ in range(MAX_TOPICS):
        best = []
        for examples in candidates.values():
            if len(examples) <= len(best):
                continue
            available = [q for q in examples.values() if q not in used]
            if len(available) > len(best):
                best = available
        if not best:
            break
        topics.append(best)
        used.update(best)
    return topics


def _thesis(candidate: str, quotes: list[Quote]) -> tuple[str, Literal["generated", "extractive"]]:
    # Не принимаем новую статистику, прямую речь и тезисы без связи с исходными текстами.
    text = " ".join(candidate.split()).rstrip(".!?…")
    evidence = " ".join(q.text for q in quotes)
    terms = set(_terms(text))
    if (
        0 < len(text) <= 160
        and not re.search(r'[\d%"«»]|[.!?]\s', text)
        and terms
        and len(terms.intersection(_terms(evidence))) >= 0.6 * len(terms)
        and any(
            bool(re.search(r"\bне\b", text, re.I)) == bool(re.search(r"\bне\b", q.text, re.I))
            for q in quotes
        )
    ):
        return text, "generated"
    # Предпочитаем короткую общую формулировку деталям, упомянутым лишь одним автором.
    source = " ".join(min(quotes, key=lambda q: len(q.text)).text.split())
    if len(source) > 160:
        source = source[:159].rsplit(" ", 1)[0] + "…"
    return source, "extractive"


def _points(topics: list[list[Quote]], sources: dict[str, str]) -> list[Point]:
    if not topics:
        return []
    inputs = ["\n".join(q.text for q in topic[:2]) for topic in topics]
    try:
        candidates = generator.generate(inputs)
    except OSError:
        logger.warning("Веса ruT5 недоступны, выбираем тезисы из исходных фрагментов")
        candidates = [""] * len(topics)

    points = []
    for topic, candidate in zip(topics, candidates, strict=True):
        quotes = topic[:2]
        text, method = _thesis(candidate, quotes)
        for quote in quotes:
            if not quote.text or quote.text not in sources[quote.review_id]:
                raise ValueError("Цитата не найдена в исходном отзыве")
        points.append(Point(text, method, len(topic), quotes))
    return points


def _conclusion(
    n: int, counts: dict[str, int], praise: list[Point], complaints: list[Point]
) -> str:
    noun = "отзывов"
    if not 11 <= n % 100 <= 14:
        if n % 10 == 1:
            noun = "отзыв"
        elif 2 <= n % 10 <= 4:
            noun = "отзыва"
    sentences = [f"В выборке {n} {noun} с текстом."]
    if not praise and not complaints:
        return sentences[0] + " Все тексты нейтральны. Явной похвалы и жалоб не выявлено."
    if praise and complaints and n == 1:
        sentences.append("Автор отметил и достоинства, и недостатки.")
    elif praise and complaints:
        sentences.append(
            f"Похвала встречается в {counts['positive']} из них, жалобы — в {counts['negative']}."
        )
    elif praise:
        sentences.append("В текстах есть похвала, явных жалоб не выявлено.")
    else:
        sentences.append("В текстах есть жалобы, явной похвалы не выявлено.")
    for section in (praise, complaints):
        if section:
            statement = section[0].text
            ending = "" if statement.endswith((".", "!", "?", "…")) else "."
            sentences.append(statement[:1].upper() + statement[1:] + ending)
    return " ".join(sentences)


def summarize(reviews: list[Review], classify: Callable[[list[str]], list[Label]]) -> Summary:
    sources = {r.id: r.text for r in reviews if r.text and r.text.strip()}
    if not sources:
        return Summary(
            status="insufficient_data",
            reason="no_text_reviews",
            model_version="summary-1",
            text_count=0,
            excluded_count=len(reviews),
            small_sample=False,
            conclusion="Недостаточно текстовых данных для суммаризации.",
            praise=[],
            complaints=[],
        )

    by_label = defaultdict(list)
    pending = []
    for review in sorted(reviews, key=lambda r: r.id):
        fragments = _fragments(review)
        if review.label and len(fragments) == 1:
            by_label[review.label].extend(fragments)
        else:
            pending.extend(fragments)

    # В смешанном отзыве одна общая метка не определяет тональность отдельных фраз.
    if pending:
        for quote, label in zip(pending, classify([q.text for q in pending]), strict=True):
            by_label[label].append(quote)
    positive = _topics(by_label["positive"])
    negative = _topics(by_label["negative"])
    points = _points(positive + negative, sources)
    praise, complaints = points[: len(positive)], points[len(positive) :]
    counts = {label: len({q.review_id for q in quotes}) for label, quotes in by_label.items()}
    version = "summary-1"
    if any(point.method == "generated" for point in points):
        version += "+" + generator.VERSION
    return Summary(
        status="ok",
        reason=None,
        model_version=version,
        text_count=len(sources),
        excluded_count=len(reviews) - len(sources),
        small_sample=len(sources) < 5,
        conclusion=_conclusion(len(sources), counts, praise, complaints),
        praise=praise,
        complaints=complaints,
    )
