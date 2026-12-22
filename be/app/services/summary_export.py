import re
from html import escape
from io import BytesIO
from itertools import groupby
from pathlib import Path
from uuid import UUID

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate

from app.models import Organization, Point, Review, Source
from app.schemas.review_selection import MOSCOW
from app.schemas.summary import SummaryExport
from app.scope import OrgScope
from app.services.review_selection import select_reviews
from app.services.sources import select_sources


class UnicodeTTFont(TTFont):
    def addObjects(self, doc):
        subset_count = len(self.state[doc].subsets)
        super().addObjects(doc)
        prefix = doc.fontMapping[self.fontName][1:]
        for index in range(subset_count):
            font = doc.idToObject[f"{prefix}+{index}"]
            cmap = doc.idToObject[font.ToUnicode.name]
            # ReportLab записывает код за пределами BMP напрямую. PDF ожидает UTF-16BE.
            cmap.content = re.sub(
                r"(?m)^(<[0-9A-F]{2}> )<([0-9A-F]{5,6})>$",
                lambda match: (
                    match[1] + f"<{chr(int(match[2], 16)).encode('utf-16-be').hex().upper()}>"
                ),
                cmap.content,
            )


FONTS = Path(__file__).resolve().parents[1] / "fonts"
EMOJI_FONT = "NotoEmoji"
for face in ("DejaVuSans", "DejaVuSans-Bold", EMOJI_FONT):
    pdfmetrics.registerFont(UnicodeTTFont(face, str(FONTS / f"{face}.ttf")))

BODY = ParagraphStyle(
    "body", fontName="DejaVuSans", fontSize=10.5, leading=16, textColor="#182838", spaceAfter=5
)
META = ParagraphStyle("meta", parent=BODY, fontSize=9, leading=13, textColor="#46586A")
TITLE = ParagraphStyle(
    "title", parent=BODY, fontName="DejaVuSans-Bold", fontSize=22, leading=28, spaceAfter=10
)
SECTION = ParagraphStyle(
    "section",
    parent=TITLE,
    fontSize=14,
    leading=19,
    spaceBefore=13,
    spaceAfter=6,
    textColor="#12645D",
    keepWithNext=True,
)
THESIS = ParagraphStyle(
    "thesis", parent=BODY, fontName="DejaVuSans-Bold", spaceBefore=6, keepWithNext=True
)
QUOTE = ParagraphStyle("quote", parent=BODY, leftIndent=15, rightIndent=10)
LINK = ParagraphStyle("link", parent=META, leftIndent=15, textColor="#12645D")


def export_summary(scope: OrgScope, data: SummaryExport) -> bytes:
    selection = data.filters
    organization = scope.db.get_one(Organization, scope.organization_id).name
    points = "Все точки"
    if selection.point_ids:
        rows = scope.db.execute(
            scope.select(Point)
            .with_only_columns(Point.id, Point.name)
            .where(Point.id.in_(selection.point_ids))
        )
        names = dict(rows.all())
        points = ", ".join(names.get(key, str(key)) for key in selection.point_ids)

    sources = "Все источники выбранных точек"
    if selection.source_ids:
        rows = scope.db.execute(
            select_sources(scope)
            .with_only_columns(Source.id, Source.name, Point.name)
            .where(Source.id.in_(selection.source_ids))
        )
        labels = {key: f"{source} ({point})" for key, source, point in rows}
        sources = ", ".join(labels.get(key, str(key)) for key in selection.source_ids)

    # Ссылки берём только из доступных отзывов этой выборки.
    quote_ids = {q.review_id for item in data.complaints + data.praise for q in item.quotes}
    links = {}
    if quote_ids:
        rows = scope.db.execute(
            select_reviews(scope, selection)
            .with_only_columns(Review.id, Review.url, maintain_column_froms=True)
            .where(Review.id.in_(quote_ids))
        )
        links = {key: url for key, url in rows if url and url.startswith(("https://", "http://"))}
    scope.db.rollback()
    return render_summary(data, organization, points, sources, links)


def _page(canvas, doc):
    canvas.setFont("DejaVuSans-Bold", 11)
    canvas.setFillColorRGB(0.07, 0.39, 0.36)
    canvas.drawString(48, A4[1] - 40, "reo")
    canvas.setStrokeColorRGB(0.8, 0.85, 0.85)
    canvas.line(48, A4[1] - 49, A4[0] - 48, A4[1] - 49)
    canvas.setFont("DejaVuSans", 9)
    canvas.drawRightString(A4[0] - 48, 30, f"Страница {doc.page}")


def render_summary(
    data: SummaryExport, organization: str, points: str, sources: str, links: dict[UUID, str]
) -> bytes:
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        title="Сводка по отзывам",
        author="reo",
        leftMargin=42,
        rightMargin=42,
        topMargin=60,
        bottomMargin=48,
    )
    period = data.filters
    generated = data.generated_at.astimezone(MOSCOW)
    story = [Paragraph("Сводка по отзывам", TITLE)]

    def add(text: str, style: ParagraphStyle = BODY) -> None:
        # Paragraph разбирает разметку. Внешние строки всегда выводим как текст.
        primary = pdfmetrics.getFont(style.fontName).face.charToGlyph
        fallback = pdfmetrics.getFont(EMOJI_FONT).face.charToGlyph

        def needs_fallback(char: str) -> bool:
            code = ord(char)
            return code not in primary and code in fallback

        fragments = []
        for use_fallback, chars in groupby(text, key=needs_fallback):
            markup = escape("".join(chars), quote=False).replace("\n", "<br/>")
            # Сохраняем повторные пробелы в дословных цитатах при переносе строк.
            markup = re.sub(r"(?<= ) ", "&#160;", markup)
            if use_fallback:
                markup = f'<font name="{EMOJI_FONT}">{markup}</font>'
            fragments.append(markup)
        story.append(Paragraph("".join(fragments), style))

    add(organization, THESIS)
    add(f"Период: {period.date_from:%d.%m.%Y} — {period.date_to:%d.%m.%Y}", META)
    add(f"Сформировано: {generated:%d.%m.%Y, %H:%M:%S} МСК", META)
    add(f"Точки: {points}", META)
    add(f"Источники: {sources}", META)
    add(f"Текстов в сводке: {data.text_count} из {data.total} отзывов", META)
    if data.excluded_count:
        add(f"Без пригодного текста: {data.excluded_count}", META)
    if data.omitted_count:
        add(f"За пределами лимита: {data.omitted_count}", META)
    if data.small_sample:
        add("Малая выборка. Выводы основаны всего на нескольких отзывах.", META)

    add("Общий вывод", SECTION)
    add(data.conclusion)
    for title, items in (("На что жалуются", data.complaints), ("Что нравится", data.praise)):
        add(title, SECTION)
        if not items:
            add("В этой выборке нет таких тезисов.", META)
        for item in items:
            add(item.text, THESIS)
            add(f"Подтверждающих отзывов: {item.review_count}", META)
            for quote in item.quotes:
                add(f"«{quote.text}»", QUOTE)
                if url := links.get(quote.review_id):
                    link = f'<link href="{escape(url)}"><u>Открыть исходный отзыв</u></link>'
                    story.append(Paragraph(link, LINK))

    document.build(story, onFirstPage=_page, onLaterPages=_page)
    return buffer.getvalue()
