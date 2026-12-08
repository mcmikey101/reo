import hashlib
import json
import unittest
from datetime import date
from email.message import Message
from io import BytesIO
from unittest.mock import call, patch
from urllib.error import HTTPError

from app.clients.yandex_maps import collect_reviews, parse_card_url, resolve_card_url

CARD_URL = "https://yandex.com/maps/org/cafe/1234/reviews/"
SHORT_URL = "https://yandex.ru/maps/-/Test_123"


def redirect_response(url, location):
    headers = Message()
    headers["Location"] = location
    return HTTPError(url, 301, "Moved Permanently", headers, BytesIO())


def make_review(**changes):
    return {
        "businessId": "1234",
        "reviewId": "review-1",
        "updatedTime": "2024-11-30T22:30:00Z",
        "author": {"publicId": "author-1"},
        "text": "  Быстро\r\nобслужили  ",
        "rating": 5,
        **changes,
    }


def make_page(reviews, *, number, offset, pages, total, business_id="1234"):
    item = {
        "id": business_id,
        "reviewResults": {
            "reviews": reviews,
            "params": {"page": number, "offset": offset, "totalPages": pages, "count": total},
        },
    }
    state = {"stack": [{"results": {"items": [item]}}]}
    return (
        f'<html><script class="state-view">{json.dumps(state, ensure_ascii=False)}</script></html>'
    )


class TestYandexReviewsProbe(unittest.TestCase):
    def test_reads_pages_normalizes_and_deduplicates(self):
        pages = {
            1: make_page(
                [
                    make_review(),
                    make_review(reviewId="review-2", text=None, author=None),
                    make_review(reviewId="review-3", text="  ", rating=None),
                ],
                number=1,
                offset=0,
                pages=2,
                total=5,
            ),
            2: make_page(
                [make_review(text="Исправленный отзыв"), make_review(reviewId="")],
                number=2,
                offset=3,
                pages=2,
                total=5,
            ),
        }

        reviews, summary = collect_reviews(pages.__getitem__, CARD_URL)

        self.assertEqual(summary["pages"], 2)
        self.assertEqual(summary["reported_count"], 5)
        self.assertEqual(summary["unique"], 2)
        self.assertEqual(summary["duplicates"], 1)
        self.assertEqual(
            summary["rejected"],
            {"нет текста и оценки": 1, "отсутствует или некорректен reviewId": 1},
        )
        self.assertEqual(summary["without_text"], 1)
        self.assertEqual(summary["oldest_date"], "2024-12-01")
        self.assertEqual(reviews[0].date, date(2024, 12, 1))
        self.assertEqual(reviews[0].source_updated_at, "2024-11-30T22:30:00Z")
        self.assertEqual(reviews[0].text, "Быстро\nобслужили")
        self.assertEqual(reviews[0].rating, 5.0)
        self.assertEqual(
            reviews[0].url,
            "https://yandex.com/maps/org/1234/reviews?reviews%5BpublicId%5D=author-1&utm_source=review",
        )
        self.assertIsNone(reviews[1].url)
        self.assertEqual(
            reviews[0].dedup_key, hashlib.sha256(b'["external_id","review-1"]').hexdigest()
        )

    def test_stops_at_600_even_when_card_reports_more(self):
        visited = []

        def read_html(page_number):
            visited.append(page_number)
            offset = (page_number - 1) * 50
            rows = [make_review(reviewId=str(i)) for i in range(offset, offset + 50)]
            return make_page(rows, number=page_number, offset=offset, pages=16, total=782)

        _, summary = collect_reviews(read_html, CARD_URL)

        self.assertEqual(visited, list(range(1, 13)))
        self.assertEqual(summary["unique"], 600)
        self.assertEqual(summary["reported_count"], 782)
        self.assertTrue(summary["limited_to_600"])

    def test_rejects_wrong_card_review_and_page(self):
        cases = [
            (
                make_page([], number=1, offset=0, pages=0, total=0, business_id="999"),
                "другой точки",
            ),
            (
                make_page([make_review(businessId="999")], number=1, offset=0, pages=1, total=1),
                "отзыв другой точки",
            ),
            (make_page([], number=2, offset=0, pages=2, total=1), "некорректная пагинация"),
        ]
        for html, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                collect_reviews(lambda _, page=html: page, CARD_URL)

    def test_card_with_no_reviews_returns_empty_result(self):
        item = {"id": "1234", "ratingData": {"reviewCount": 0}}
        state = {"stack": [{"results": {"items": [item]}}]}
        page = f'<script class="state-view">{json.dumps(state)}</script>'

        reviews, summary = collect_reviews(lambda _: page, CARD_URL)

        self.assertEqual(reviews, [])
        self.assertEqual(summary["reported_count"], 0)
        self.assertIsNone(summary["oldest_date"])

    def test_accepts_only_full_yandex_card_url(self):
        self.assertEqual(
            parse_card_url("https://yandex.com/maps/org/cafe/1234?q=cafe"), (CARD_URL, "1234")
        )
        with self.assertRaisesRegex(ValueError, "полная HTTPS-ссылка"):
            parse_card_url("https://example.org/maps/org/cafe/1234/reviews/")

    @patch("app.clients.yandex_maps.build_opener")
    def test_full_card_url_needs_no_redirect(self, build_opener):
        self.assertEqual(resolve_card_url(CARD_URL), (CARD_URL, "1234"))
        build_opener.assert_not_called()

    @patch("app.clients.yandex_maps.build_opener")
    def test_resolves_short_url_to_card(self, build_opener):
        intermediate = "https://yandex.com/maps/-/Second_123"
        open_url = build_opener.return_value.open
        open_url.side_effect = [
            redirect_response(SHORT_URL, intermediate),
            redirect_response(intermediate, "/maps/org/cafe/1234/?from=share"),
        ]

        self.assertEqual(resolve_card_url(f"{SHORT_URL}?from=share"), (CARD_URL, "1234"))
        self.assertEqual(
            open_url.call_args_list, [call(SHORT_URL, timeout=20), call(intermediate, timeout=20)]
        )

    @patch("app.clients.yandex_maps.build_opener")
    def test_refuses_redirect_outside_yandex_cards(self, build_opener):
        for location in (
            "https://example.org/maps/-/Second_123",
            "http://yandex.ru/maps/-/Second_123",
            "/maps/search/cafe/",
        ):
            with self.subTest(location=location):
                open_url = build_opener.return_value.open
                open_url.reset_mock()
                open_url.side_effect = redirect_response(SHORT_URL, location)

                with self.assertRaises(ValueError):
                    resolve_card_url(SHORT_URL)
                open_url.assert_called_once_with(SHORT_URL, timeout=20)
