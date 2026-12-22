import { ArrowRight, TextQuote, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useState } from 'react'

import { selectionParams, type Selection } from '../api/dashboard'
import { useSummary, type Thesis } from '../api/insights'
import { usePoints } from '../api/points'
import { buttonClass } from '../components/button'
import { EmptyState } from '../components/EmptyState'
import { ExportButton } from '../components/ExportButton'
import { PageHeader } from '../components/PageHeader'
import { cx } from '../lib/cx'
import { DashboardFilters } from './dashboard/DashboardFilters'
import { SelectedReviews } from './dashboard/SelectedReviews'
import { useAnalyticsSelection } from './dashboard/useAnalyticsSelection'

function keyFor(selection: Selection) {
  return selectionParams({ ...selection, point_ids: [...selection.point_ids].sort(), source_ids: [...selection.source_ids].sort() }).toString()
}

function Theses({ kind, items, total, open }: {
  kind: 'complaints' | 'praise'
  items: Thesis[]
  total: number
  open: (id: string) => void
}) {
  const positive = kind === 'praise'
  const Icon = positive ? ThumbsUp : ThumbsDown
  return <section aria-labelledby={kind} className="min-w-0 overflow-hidden rounded-sheet border border-line bg-surface [overflow-wrap:anywhere]">
    <header className={cx('flex flex-wrap items-center gap-2 px-4 py-4 sm:px-5',
      positive ? 'bg-pos-tint text-pos-ink' : 'bg-neg-tint text-neg-ink')}>
      <Icon aria-hidden className="size-5 shrink-0" />
      <h2 id={kind} className="text-panel">{positive ? 'Что нравится' : 'На что жалуются'}</h2>
      <span className="ml-auto rounded-full bg-surface/80 px-2.5 py-1 text-small font-medium">
        {items.length} {items.length === 1 ? 'тезис' : items.length ? 'тезиса' : 'тезисов'}
      </span>
    </header>
    {!items.length && <p className="p-5 text-ink-2">В этой выборке нет таких тезисов.</p>}
    <div className="divide-y divide-line px-4 sm:px-5">
      {items.map((item, index) => <article className="space-y-3 py-5" key={index}>
        <div className="flex items-start gap-2.5">
          <span aria-hidden className={cx('grid size-5 shrink-0 place-items-center rounded-md text-small font-semibold',
            positive ? 'bg-pos-tint text-pos-ink' : 'bg-neg-tint text-neg-ink')}>{index + 1}</span>
          <h3 className="text-widget">{item.text}</h3>
        </div>
        <div className="space-y-1.5 sm:ml-7.5">
          <p className="text-small text-ink-2">
            <span className="font-semibold text-ink">{item.review_count} из {total}</span> отзывов в сводке
          </p>
          <div aria-hidden className="h-1 overflow-hidden rounded-full bg-surface-3">
            <div className={cx('h-full rounded-full', positive ? 'bg-pos' : 'bg-neg')}
              style={{ width: (total ? 100 * item.review_count / total : 0) + '%' }} />
          </div>
        </div>
        <div className="space-y-2 sm:ml-7.5">
          {item.quotes.map((quote, i) => <button key={i} onClick={() => open(quote.review_id)}
            className={cx('group flex w-full cursor-pointer items-center justify-between gap-3 rounded-r-ctl border-l-2 bg-surface-2 px-3 py-2.5 text-left leading-relaxed transition-colors',
              positive ? 'border-pos hover:bg-pos-tint' : 'border-neg hover:bg-neg-tint')}>
            <span>«{quote.text}»<span className="sr-only"> Открыть исходный отзыв</span></span>
            <ArrowRight aria-hidden className="size-4 shrink-0 text-ink-3 group-hover:text-ink" />
          </button>)}
        </div>
      </article>)}
    </div>
  </section>
}

export function SummaryPage() {
  const { selection, params, sources, valid, waitingForSources, change, reset } = useAnalyticsSelection()
  const points = usePoints('')
  const pointList = points.data?.pages.flatMap(p => p.items)
  const { data, generate, pending, error } = useSummary()
  const [id, setId] = useState<string>()
  const stale = data && keyFor(selection) !== keyFor(data.filters)

  return <>
    <PageHeader title="Суммаризация" description="Выводы по отзывам с цитатами и ссылками на исходные тексты"
      actions={<button className={buttonClass({ kind: 'primary' })} disabled={pending || !valid || waitingForSources}
        onClick={() => generate(params)}>
        {pending ? 'Формируем…' : error ? 'Повторить' : data ? 'Обновить' : 'Сформировать'}
      </button>} />
    <DashboardFilters selection={selection} sources={sources} onChange={change} reset={reset} />
    {!valid && <p role="alert">Проверьте период. Начальная дата должна быть не позже конечной.</p>}
    {valid && waitingForSources && <output>Проверяем источники выборки…</output>}
    {pending && <output>Формируем сводку. Это может занять до двух минут.</output>}
    {error && <p role="alert">Не удалось сформировать сводку. {error.message}</p>}
    {!data && !pending && !error && <EmptyState icon={TextQuote} title="Суммаризация ещё не сформирована"
      text="Выберите точки, источники и период, затем нажмите «Сформировать», чтобы увидеть вывод и цитаты." />}
    {data && <>
      <section className="space-y-2 rounded-sheet border border-line bg-surface p-5">
        {stale && <output className="block rounded-ctl bg-warn-tint p-3 text-warn-ink">
          <strong>Устарела.</strong> Сводка относится к предыдущей выборке. Нажмите «Обновить», чтобы применить новые фильтры.
        </output>}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-panel">{data.status === 'ok' ? 'Общий вывод' : 'Недостаточно данных'}</h2>
          {data.status === 'ok' && <ExportButton key={data.generated_at} format="PDF" summary={data} />}
        </div>
        <p className="max-w-[85ch] text-base leading-relaxed [overflow-wrap:anywhere]">{data.conclusion}</p>
        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1 border-t border-line pt-3 text-small text-ink-2">
          <span>Текстов в сводке — <b className="text-ink">{data.text_count} из {data.total}</b></span>
          <span>{data.filters.date_from.split('-').reverse().join('.')} — {data.filters.date_to.split('-').reverse().join('.')}</span>
          <span className="[overflow-wrap:anywhere]">
            {data.filters.point_ids.map(point => pointList?.find(p => p.id === point)?.name ?? point).join(', ') || 'Все точки'}
            {' · '}{data.filters.source_ids.map(source => sources.data?.find(s => s.id === source)?.name ?? source).join(', ') || 'Все источники'}
          </span>
          <span>Сформировано {new Date(data.generated_at).toLocaleString('ru-RU', { timeZone: 'Europe/Moscow', dateStyle: 'short', timeStyle: 'short' })} МСК</span>
        </div>
        {data.small_sample && <p>Малая выборка. Выводы основаны всего на нескольких отзывах.</p>}
        {data.omitted_count > 0 && <p>За пределами лимита осталось отзывов — {data.omitted_count}.</p>}
        {data.status !== 'ok' && <p>Расширьте период или измените источники и обновите сводку.</p>}
      </section>
      {data.status === 'ok' && <div className="grid items-start gap-4 lg:grid-cols-2">
        <Theses kind="complaints" total={data.text_count} items={data.complaints} open={setId} />
        <Theses kind="praise" total={data.text_count} items={data.praise} open={setId} />
      </div>}
    </>}
    {id && <SelectedReviews target={{ id }} onClose={() => setId(undefined)} />}
  </>
}
