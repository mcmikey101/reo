import { Link } from 'react-router'

import { selectionParams, type Dashboard } from '../../api/dashboard'
import { WeeklyChart } from './WeeklyChart'

const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })
const panel = 'min-w-0 rounded-sheet border border-line bg-surface p-4 sm:p-5'
const display = (value: number | null, unit = '') => value === null ? '—' : number.format(value) + unit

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
      <WeeklyChart weekly={data.weekly} forecast={data.forecast} reviewLink={reviewLink} />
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
