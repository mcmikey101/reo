import hashlib
import unittest
from datetime import date

from scripts.probe_rocketdata_reviews import collect_reviews


def make_review(**changes):
    return {
        "company": {"id": 123},
        "catalog_id": 2,
        "id": 101,
        "origin_id": "review-A",
        "created_in_catalog": "2024-11-30T22:30:00Z",
        "comment": "  Быстро\r\nобслужили  ",
        "rating": 5,
        "origin_url": "https://example.org/reviews/101",
        **changes,
    }


class TestRocketDataProbe(unittest.TestCase):
    def test_pagination_and_deduplication(self):
        calls = []
        pages = iter(
            [
                {
                    "next": "https://api.rocketdata.io/public/v4/reviews/?cursor=a%2Bb%3D",
                    "results": [
                        make_review(),
                        make_review(id=102, origin_id=None, origin_url="", comment=" "),
                        make_review(id=103, created_in_catalog="2024-11-30T22:30:00"),
                    ],
                },
                {
                    "next": None,
                    "results": [
                        make_review(comment="Исправленный отзыв"),
                        make_review(
                            id=102, origin_id="", origin_url=None, comment=None, rating=5.0
                        ),
                        make_review(id=104, origin_id="review-B", is_hidden=True),
                        make_review(
                            id=105,
                            origin_id="review-C",
                            created_in_catalog="2026-12-01T08:00:00+03:00",
                            rating=None,
                        ),
                    ],
                },
            ]
        )

        def read_page(params):
            calls.append(params.copy())
            return next(pages)

        reviews, summary = collect_reviews(read_page, 123, 50)

        self.assertEqual(calls[0]["company_ids"], 123)
        self.assertEqual(calls[0]["catalog_ids"], 2)
        self.assertEqual(calls[1], {**calls[0], "cursor": "a+b="})
        self.assertEqual(reviews[0].date, date(2024, 12, 1))
        self.assertEqual(reviews[0].text, "Быстро\nобслужили")
        self.assertEqual(
            reviews[0].dedup_key, hashlib.sha256(b'["external_id","review-A"]').hexdigest()
        )
        self.assertIsNone(reviews[1].text)
        self.assertEqual(
            reviews[1].dedup_key, hashlib.sha256(b'["2024-12-01",null,5.0]').hexdigest()
        )
        self.assertEqual(
            summary,
            {
                "pages": 2,
                "received": 7,
                "unique": 3,
                "duplicates": 2,
                "hidden_or_deleted": 1,
                "rejected": {"дата без смещения от UTC": 1},
                "without_origin_id": 1,
                "without_url": 1,
                "without_text": 1,
                "without_rating": 1,
                "oldest_date": "2024-12-01",
                "newest_date": "2026-12-01",
                "history_days": 731,
            },
        )

    def test_rejects_reviews_outside_requested_scope(self):
        for other in (make_review(company={"id": 456}), make_review(catalog_id=9)):
            with (
                self.subTest(other=other),
                self.assertRaisesRegex(ValueError, "за пределами указанной точки и каталога"),
            ):
                collect_reviews(
                    lambda _, review=other: {"next": None, "results": [review]}, 123, 50
                )

    def test_rejects_wrong_next_and_repeated_cursor(self):
        for value, message in (
            ("https://example.org/public/v4/reviews/?cursor=x", "за пределами эндпоинта"),
            ("already-seen", "повторил курсор"),
        ):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, message):
                collect_reviews(lambda _, cursor=value: {"next": cursor, "results": []}, 123, 50)
