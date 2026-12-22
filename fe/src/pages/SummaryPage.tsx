import { TextQuote } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { readSelection, selectionParams, useDashboardSources, type Selection } from '../api/dashboard'
import { useSummary, type Thesis } from '../api/insights'
import { usePoints } from '../api/points'
import { buttonClass } from '../components/button'
import { EmptyState } from '../components/EmptyState'
import { PageHeader } from '../components/PageHeader'
import { DashboardFilters } from './dashboard/DashboardFilters'
import { SelectedReviews } from './dashboard/SelectedReviews'

function keyFor(selection: Selection) {
  return selectionParams({ ...selection, point_ids: [...selection.point_ids].sort(), source_ids: [...selection.source_ids].sort() }).toString()
}

function Theses({ title, items, open }: { title: string; items: Thesis[]; open: (id: string) => void }) {
  return <section className="min-w-0 space-y-4 rounded-sheet border border-line bg-surface p-5 [overflow-wrap:anywhere]">
    <h2 className="text-panel">{title}</h2>
    {!items.length && <p className="text-ink-2">В этой выборке нет таких тезисов.</p>}
    {items.map((item, index) => <article className="space-y-2 border-t border-line pt-4" key={index}>
      <h3 className="font-semibold">{item.text}</h3>
      <p className="text-small text-ink-2">Подтверждающих отзывов — {item.review_count}</p>
      {item.quotes.map((quote, i) => <button key={i} onClick={() => open(quote.review_id)}
        className="block w-full cursor-pointer rounded-r-ctl border-l-2 border-input-line p-3 text-left hover:bg-hover">
        «{quote.text}»
        <span className="mt-1 block text-small text-ink-2 underline">Открыть исходный отзыв</span>
      </button>)}
    </article>)}
  </section>
}

export function SummaryPage() {
  const [search, setSearch] = useSearchParams()
  const selection = readSelection(search)
  const sources = useDashboardSources(true)
  const points = usePoints('')
  const pointList = points.data?.pages.flatMap(p => p.items)
  const { data, generation, pending } = useSummary()
  const [id, setId] = useState<string>()
  const valid = !!selection.date_from && selection.date_from <= selection.date_to
  const stale = data && keyFor(selection) !== keyFor(data.filters)

  function change(next: Selection) {
    if (next.point_ids.length && sources.data) {
      next.source_ids = next.source_ids.filter(sourceId =>
        sources.data.some(s => s.id === sourceId && next.point_ids.includes(s.point_id)))
    }
    setSearch(selectionParams(next), { replace: true })
  }

  return <>
    <PageHeader title="Суммаризация" description="Выводы по отзывам с цитатами и ссылками на исходные тексты"
      actions={<button className={buttonClass({ kind: 'primary' })} disabled={pending || !valid}
        onClick={() => generation.mutate(selectionParams(selection).toString())}>
        {pending ? 'Формируем…' : generation.error ? 'Повторить' : data ? 'Обновить' : 'Сформировать'}
      </button>} />
    <DashboardFilters selection={selection} sources={sources} onChange={change} reset={() => setSearch({}, { replace: true })} />
    {!valid && <p role="alert">Проверьте период. Начальная дата должна быть не позже конечной.</p>}
    {pending && <output>Формируем сводку. Это может занять до двух минут.</output>}
    {generation.error && <p role="alert">Не удалось сформировать сводку. {generation.error.message}</p>}
    {!data && !pending && !generation.error && <EmptyState icon={TextQuote} title="Суммаризация ещё не сформирована"
      text="Выберите точки, источники и период, затем нажмите «Сформировать», чтобы увидеть вывод и цитаты." />}
    {data && <>
      <section className="space-y-2 rounded-sheet border border-line bg-surface p-5">
        {stale && <output className="block rounded-ctl bg-amber-50 p-3 text-amber-900">
          <strong>Устарела.</strong> Сводка относится к предыдущей выборке. Нажмите «Обновить», чтобы применить новые фильтры.
        </output>}
        <h2 className="text-panel">{data.status === 'ok' ? 'Общий вывод' : 'Недостаточно данных'}</h2>
        <p className="text-small text-ink-2">{data.filters.date_from} — {data.filters.date_to} · Текстов в сводке — {data.text_count} из {data.total}
          {' · Сформировано '}{new Date(data.generated_at).toLocaleString('ru-RU', { timeZone: 'Europe/Moscow' })} МСК</p>
        <p className="text-small text-ink-2 [overflow-wrap:anywhere]">
          {data.filters.point_ids.map(point => pointList?.find(p => p.id === point)?.name ?? point).join(', ') || 'Все точки'}
          {' · '}{data.filters.source_ids.map(source => sources.data?.find(s => s.id === source)?.name ?? source).join(', ') || 'Все источники'}
        </p>
        <p>{data.conclusion}</p>
        {data.small_sample && <p>Малая выборка. Выводы основаны всего на нескольких отзывах.</p>}
        {data.omitted_count > 0 && <p>За пределами лимита осталось отзывов — {data.omitted_count}.</p>}
        {data.status !== 'ok' && <p>Расширьте период или измените источники и обновите сводку.</p>}
      </section>
      {data.status === 'ok' && <div className="grid items-start gap-4 md:grid-cols-2">
        <Theses title="На что жалуются" items={data.complaints} open={setId} />
        <Theses title="Что нравится" items={data.praise} open={setId} />
      </div>}
    </>}
    {id && <SelectedReviews target={{ id }} onClose={() => setId(undefined)} />}
  </>
}
