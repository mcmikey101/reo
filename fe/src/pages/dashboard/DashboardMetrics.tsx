import { useState } from 'react'
import { Link } from 'react-router'

import { selectionParams, type Dashboard } from '../../api/dashboard'
import { buttonClass } from '../../components/button'

const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })
const panel = 'min-w-0 rounded-sheet border border-line bg-surface p-4 sm:p-5'
const dateLabel = (date: string) => date.slice(8, 10) + '.' + date.slice(5, 7)
const display = (value: number | null, unit = '') => value === null ? '—' : number.format(value) + unit

function WeeklyChart({ weekly, reviewLink }: Pick<Dashboard, 'weekly'> & {
  reviewLink: (filters?: Record<string, string>) => string
}) {
  const [table, setTable] = useState(false)
  const series = weekly.map(w => ({
    week: w.week_start, count: w.processed_reviews_count,
    index: w.processed_reviews_count ? 50 * (1 + w.score_sum / w.processed_reviews_count) : null,
  }))
  function weekLink(date: string) {
    const end = new Date(date + 'T00:00:00Z')
    end.setUTCDate(end.getUTCDate() + 6)
    return reviewLink({ chart_date_from: date, chart_date_to: end.toISOString().slice(0, 10) })
  }
  return <section className={panel} aria-label="Недельная динамика">
    <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="text-widget">Индекс удовлетворённости</h2><p className="mt-1 text-small text-ink-2">По неделям · шкала от 0 до 100</p></div>
      <button className={buttonClass({ size: 's' })} onClick={() => setTable(!table)}>{table ? 'Показать график' : 'Показать таблицей'}</button>
    </header>
    {table ? <div className="max-h-72 overflow-auto"><table className="w-full text-left text-small tabular-nums">
      <thead><tr><th>Начало недели</th><th>Обработано</th><th>Индекс</th></tr></thead>
      <tbody>{series.map(w => <tr key={w.week} className="border-t border-line"><td className="py-2"><Link className="underline" to={weekLink(w.week)} preventScrollReset>{w.week}</Link></td><td>{w.count}</td><td>{display(w.index)}</td></tr>)}</tbody>
    </table></div> : series.some(w => w.index !== null) ? (
      <figure className="flex gap-3" aria-label="Индекс по неделям. Точные значения доступны в таблице.">
        <div aria-hidden className="flex h-40 flex-col justify-between text-axis text-ink-3"><span>100</span><span>50</span><span>0</span></div>
        <div className="min-w-0 flex-1 overflow-x-auto pb-2">
          <div className="relative flex w-max min-w-full">
            <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 flex h-40 flex-col justify-between">
              {[0, 1, 2].map(n => <div key={n} className="border-t border-line" />)}
            </div>
            {series.map(w => <Link key={w.week} to={weekLink(w.week)} className="relative min-w-16 flex-1 rounded-ctl px-1 text-center hover:bg-hover" preventScrollReset
              aria-label={'Отзывы за неделю с ' + w.week}
              title={w.week + ' · ' + display(w.index) + ' · обработано ' + w.count}>
              <div className="flex h-40 items-end justify-center">
                {w.index === null ? <span className="text-ink-3">—</span> :
                  <div className="min-h-px w-7 max-w-full rounded-t bg-accent" style={{ height: w.index + '%' }} />}
              </div>
              <span className="mt-2 block text-axis text-ink-2">{dateLabel(w.week)}</span>
            </Link>)}
          </div>
        </div>
      </figure>
    ) : <p className="py-8 text-center text-small text-ink-2">За этот период нет обработанных отзывов с индексом.</p>}
  </section>
}

export function DashboardMetrics({ data }: { data: Dashboard }) {
  const k = data.kpis
  function reviewLink(filters: Record<string, string> = {}) {
    const query = selectionParams(data.filters)
    query.set('view', 'reviews')
    for (const [key, value] of Object.entries(filters)) query.set(key, value)
    return '?' + query
  }
  const cards = [
    ['Индекс удовлетворённости', display(k.satisfaction_index), 'Из 100 · обработано ' + k.processed_reviews_count, null],
    ['Отзывы', display(k.reviews_count), 'За выбранный период', reviewLink()],
    ['Доля негатива', display(k.negative_share_pct, '%'), 'Среди отзывов с тональностью', reviewLink({ sentiment: 'negative' })],
    ['Средний рейтинг', display(k.average_rating), 'Из 5 · оценок ' + k.ratings_count, null],
    ['Доля позитива', display(k.positive_share_pct, '%'), 'Среди отзывов с тональностью', reviewLink({ sentiment: 'positive' })],
  ]
  const counts = data.sentiment_counts
  const rows = [
    { label: 'Позитивные', count: counts.positive, color: 'bg-pos', sentiment: 'positive' },
    { label: 'Нейтральные', count: counts.neutral, color: 'bg-neu', sentiment: 'neutral' },
    { label: 'Негативные', count: counts.negative, color: 'bg-neg', sentiment: 'negative' },
    { label: 'Без тональности', count: k.reviews_count - counts.positive - counts.neutral - counts.negative, color: 'bg-line-strong', sentiment: null },
  ]
  return <>
    <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[1.28fr_repeat(4,1fr)]">
      {cards.map(([label, value, note, href]) => <div key={label} className={panel}>
        <dt className="text-small font-medium text-ink-2">{href ? <Link className="underline" to={href} preventScrollReset>{label}</Link> : label}</dt>
        <dd className="my-2 text-3xl font-semibold tabular-nums">{value}</dd><dd className="text-caption text-ink-3">{note}</dd>
      </div>)}
    </dl>
    <div className="grid gap-4 xl:grid-cols-[2fr_1fr]">
      <WeeklyChart weekly={data.weekly} reviewLink={reviewLink} />
      <section className={panel} aria-label="Распределение тональности">
        <h2 className="text-widget">Тональность отзывов</h2>
        <div aria-hidden className="my-5 flex h-3 overflow-hidden rounded-full bg-surface-2">
          {rows.filter(r => r.count > 0).map(r => <span key={r.label} className={r.color} style={{ flex: r.count }} />)}
        </div>
        <dl className="space-y-2">{rows.map(r => <div key={r.label} className="flex justify-between gap-3 text-small">
          <dt className="flex items-center gap-2"><span className={'size-2 rounded-full ' + r.color} />
            {r.sentiment ? <Link className="underline" to={reviewLink({ sentiment: r.sentiment })} preventScrollReset>{r.label}</Link> : r.label}
          </dt>
          <dd className="font-semibold tabular-nums">{r.count}</dd>
        </div>)}</dl>
      </section>
    </div>
  </>
}
