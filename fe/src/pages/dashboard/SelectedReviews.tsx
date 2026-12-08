import { ArrowLeft, ExternalLink } from 'lucide-react'
import { Link } from 'react-router'

import { reviewSentiment, reviewsPageSize, sentiments, useSelectedReviews, type Sentiment } from '../../api/dashboard'
import { buttonClass } from '../../components/button'
import { PageHeader } from '../../components/PageHeader'
import { paths } from '../../paths'

function originalUrl(url: string | null) {
  if (!url) return null
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : null
  } catch {
    return null
  }
}

export function SelectedReviews({ selection, search }: { selection: string; search: URLSearchParams }) {
  const requestedOffset = Number(search.get('offset'))
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 && requestedOffset % reviewsPageSize === 0
    ? requestedOffset : 0
  const query = new URLSearchParams(selection)
  for (const key of ['sentiment', 'chart_date_from', 'chart_date_to']) {
    const value = search.get(key)
    if (value) query.set(key, value)
  }
  const panel = new URLSearchParams(query)
  panel.set('view', 'reviews')
  if (offset) query.set('offset', String(offset))
  const reviews = useSelectedReviews(query.toString())
  const sentiment = query.get('sentiment') as Sentiment | null
  const chartFrom = query.get('chart_date_from')
  const chartTo = query.get('chart_date_to')

  function pageLink(nextOffset: number) {
    const params = new URLSearchParams(panel)
    if (nextOffset) params.set('offset', String(nextOffset))
    return '?' + params
  }

  return <>
    <PageHeader title="Отзывы" actions={<Link className={buttonClass()} to={paths.dashboard + '?' + selection}>
      <ArrowLeft aria-hidden className="size-4" />К дашборду
    </Link>} />
    <section aria-labelledby="selected-reviews" className="rounded-sheet border border-line bg-surface p-4 sm:p-5">
      <h2 id="selected-reviews" className="text-widget">Отзывы по выборке</h2>
      <p className="mt-1 text-small text-ink-2">
        {query.get('date_from')} — {query.get('date_to')}
        {sentiment && Object.hasOwn(sentiments, sentiment) && <> · {sentiments[sentiment]} тональность</>}
        {chartFrom && chartTo && <> · Неделя {chartFrom} — {chartTo}</>}
      </p>
      {reviews.isPending && <output className="mt-3 block">Загружаем отзывы…</output>}
      {reviews.error && <div role="alert" className="mt-3">
        <p className="mb-2">Не удалось загрузить отзывы. {reviews.error.message}</p>
        <button type="button" className={buttonClass()} onClick={() => void reviews.refetch()}>Повторить</button>
      </div>}
      {reviews.data && <>
        <p className="my-2 text-small text-ink-2">
          {reviews.data.items.length ? 'Показано ' + (offset + 1) + '–' + (offset + reviews.data.items.length) : 'Показано 0'} из {reviews.data.total}
        </p>
        {!reviews.data.items.length && <p className="mt-3">{reviews.data.total === 0
          ? 'В этой выборке нет отзывов.' : 'На этой странице нет отзывов.'}</p>}
        <ul>{reviews.data.items.map(review => {
          const url = originalUrl(review.url)
          return <li key={review.id} className="space-y-1.5 border-t border-line py-4">
            <p className="font-semibold">{review.point.name} · {review.source.name}</p>
            <p className="text-small text-ink-2">{review.date} · {review.rating === null ? 'Без оценки' : review.rating + ' из 5'} · {reviewSentiment(review)}</p>
            <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{review.text || 'Без текста'}</p>
            {url && <a className="inline-flex items-center gap-1.5 text-small underline" href={url} target="_blank" rel="noopener noreferrer">
              Открыть оригинал <ExternalLink aria-hidden className="size-3.5" />
            </a>}
          </li>
        })}</ul>
        {(offset > 0 || offset + reviewsPageSize < reviews.data.total) && <nav aria-label="Страницы отзывов" className="mt-3 flex flex-wrap gap-2">
          {offset > 0 && <Link className={buttonClass()} to={pageLink(Math.max(0, offset - reviewsPageSize))}>Предыдущая</Link>}
          {offset + reviewsPageSize < reviews.data.total && <Link className={buttonClass()} to={pageLink(offset + reviewsPageSize)}>Следующая</Link>}
        </nav>}
      </>}
    </section>
  </>
}
