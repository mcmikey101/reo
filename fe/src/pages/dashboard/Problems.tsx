import { useState } from 'react'

import type { ReviewTarget } from '../../api/dashboard'
import { useProblems, type ProblemGroup } from '../../api/insights'
import { buttonClass } from '../../components/button'
import { SelectedReviews } from './SelectedReviews'

function WeeklyCounts({ weekly, weeks }: { weekly: ProblemGroup['weekly']; weeks: string[] }) {
  const counts = new Map(weekly.map(w => [w.week_start, w.review_count]))
  const max = Math.max(1, ...weekly.map(w => w.review_count))
  return <div className="min-w-0 overflow-x-auto">
    <ol aria-label="Отзывы по неделям" className="flex gap-1 text-caption">
      {weeks.map(date => <li key={date} className="flex w-14 shrink-0 flex-col items-center gap-1">
        <span>{counts.get(date) ?? 0}</span>
        <div className="flex h-9 items-end">
          <span className="w-5 rounded-t bg-neg" style={{ height: (counts.get(date) ?? 0) / max * 100 + '%' }} />
        </div>
        <time dateTime={date} title={date}>{date.slice(5).split('-').reverse().join('.')}</time>
      </li>)}
    </ol>
  </div>
}

export function Problems({ params, weeks }: { params: string; weeks: string[] }) {
  const { data, error, isFetching, refetch } = useProblems(params)
  const [target, setTarget] = useState<ReviewTarget>()
  return <section className="min-w-0 space-y-3 rounded-sheet border border-line bg-surface p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-panel">Проблемы клиентов</h2>
      <button className={buttonClass({ size: 's' })} disabled={isFetching} onClick={() => void refetch()}>
        {error ? 'Повторить' : 'Обновить группы'}
      </button>
    </div>
    {isFetching && <output>Ищем похожие жалобы…</output>}
    {error && <p role="alert">Не удалось сгруппировать жалобы. {error.message}</p>}
    {data && (!data.groups.length ? <p>{data.message || 'Недостаточно похожих жалоб.'}</p> : <>
      <p className="text-small text-ink-2">Доля от всех отзывов в выборке ({data.total}). На графике — число жалоб по неделям.</p>
      {data.groups.map(group => <article key={group.review_ids[0]}
        className="grid items-center gap-4 border-t border-line pt-4 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto]">
        <div>
          <h3 className="font-semibold [overflow-wrap:anywhere]">{group.name}</h3>
          <p className="mt-1 text-small">Отзывов — {group.review_count} · {group.share_pct.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%</p>
        </div>
        <WeeklyCounts weekly={group.weekly} weeks={weeks} />
        <button className={buttonClass()} aria-label={'Отзывы группы «' + group.name + '»'}
          onClick={() => setTarget({ name: group.name, filters: data.filters, review_ids: group.review_ids })}>Отзывы группы</button>
      </article>)}
    </>)}
    {target && <SelectedReviews target={target} onClose={() => setTarget(undefined)} />}
  </section>
}
