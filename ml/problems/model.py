"""Группировка жалоб без фиксированного числа тем или словаря категорий."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import log

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import pdist

MODEL_VERSION = "problems-1"
MIN_SIMILARITY = 0.70
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_STOP = set(
    "и а но что как в во с со из на у по к от за для я мы мне это очень уже был была".split()
)


@dataclass(frozen=True)
class Complaint:
    id: str
    text: str
    vector: list[float]


@dataclass(frozen=True)
class Group:
    name: str
    review_ids: list[str]


def _phrases(text: str) -> set[str]:
    phrases = set()
    for part in re.split(r"[^\w\s]+", text.lower()):
        words = _WORD.findall(part)
        for n in (2, 3):
            for i in range(len(words) - n + 1):
                phrase = words[i : i + n]
                if phrase[0] not in _STOP and phrase[-1] not in _STOP:
                    phrases.add(" ".join(phrase))
    return phrases


def _name(members: list[Complaint], counts: Counter[str], corpus: Counter[str], total: int) -> str:
    # Частота считается по отзывам. Снижаем вес оборотов, общих для нескольких тем.
    def score(phrase: str) -> tuple[float, int, str]:
        weight = counts[phrase] * (1 + log((total + 1) / (corpus[phrase] + 1)))
        return weight, len(phrase.split()), phrase

    repeated = [phrase for phrase, count in counts.items() if count >= 2]
    if repeated:
        return max(repeated, key=score).capitalize()[:100]

    # Если формулировки разные, берём фрагмент ближайшего к центру отзыва.
    vectors = np.asarray([review.vector for review in members])
    central = members[int(np.argmax(vectors @ vectors.mean(axis=0)))]
    excerpt = " ".join(central.text.split())
    return excerpt if len(excerpt) <= 100 else excerpt[:99].rstrip() + "…"


def cluster(reviews: list[Complaint]) -> tuple[list[Group], list[str]]:
    """Средняя косинусная близость между группами. На входе минимум два отзыва."""
    ordered = sorted(reviews, key=lambda review: review.id)
    distances = pdist([review.vector for review in ordered], metric="cosine")
    tree = linkage(distances, method="average")
    labels = fcluster(tree, t=1 - MIN_SIMILARITY, criterion="distance")
    clusters = defaultdict(list)
    for label, review in zip(labels, ordered, strict=True):
        clusters[label].append(review)

    phrases = {review.id: _phrases(review.text[:1000]) for review in ordered}
    corpus = Counter(phrase for terms in phrases.values() for phrase in terms)
    groups = []
    ungrouped = []
    for members in clusters.values():
        if len(members) == 1:
            ungrouped.append(members[0].id)
            continue
        counts = Counter(phrase for review in members for phrase in phrases[review.id])
        name = _name(members, counts, corpus, len(ordered))
        groups.append(Group(name=name, review_ids=[review.id for review in members]))
    groups.sort(key=lambda group: (-len(group.review_ids), group.review_ids[0]))
    return groups, ungrouped
