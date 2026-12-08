import { ArrowLeft, ExternalLink } from 'lucide-react'
import { useLayoutEffect, useRef } from 'react'
import { Link, useNavigate } from 'react-router'

import { reviewSentiment, reviewsPageSize, sentiments, useSelectedReviews, type Sentiment } from '../../api/dashboard'
import { buttonClass } from '../../components/button'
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
  const dialog = useRef<HTMLDialogElement>(null)
  const navigate = useNavigate()
  const dashboardPath = paths.dashboard + '?' + selection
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

  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => { element.close() }
  }, [])

  useLayoutEffect(() => {
    dialog.current!.scrollTop = 0
  }, [offset])

  function pageLink(nextOffset: number) {
    const params = new URLSearchParams(panel)
    if (nextOffset) params.set('offset', String(nextOffset))
    return '?' + params
  }

  return <dialog ref={dialog} aria-labelledby="selected-reviews"
    className="dashboard-reviews fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-none overflow-auto overscroll-contain bg-surface text-ink shadow-drawer backdrop:bg-ink/25 sm:w-120"
    onCancel={(event) => {
      event.preventDefault()
      void navigate(dashboardPath, { preventScrollReset: true })
    }}>
    <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface p-4 sm:p-5">
      <h2 id="selected-reviews" className="text-panel">Отзывы по выборке</h2>
      <Link className={buttonClass()} to={dashboardPath} preventScrollReset>
        <ArrowLeft aria-hidden className="size-4" />К дашборду
      </Link>
    </header>
    <div className="p-4 sm:p-5">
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
          {offset > 0 && <Link className={buttonClass()} to={pageLink(Math.max(0, offset - reviewsPageSize))} preventScrollReset>Предыдущая</Link>}
          {offset + reviewsPageSize < reviews.data.total && <Link className={buttonClass()} to={pageLink(offset + reviewsPageSize)} preventScrollReset>Следующая</Link>}
        </nav>}
      </>}
    </div>
  </dialog>
}
