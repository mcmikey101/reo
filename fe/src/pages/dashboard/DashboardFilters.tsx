import { ChevronDown, RotateCcw } from 'lucide-react'
import { type ReactNode } from 'react'

import { useDashboardSources, type Selection } from '../../api/dashboard'
import { usePoints } from '../../api/points'
import { buttonClass } from '../../components/button'

function Choices({ title, all, ids, options, onChange, children }: {
  title: string; all: string; ids: string[]; options: { id: string; label: string }[]
  onChange: (ids: string[]) => void; children?: ReactNode
}) {
  const label = ids.length === 1 ? options.find(o => o.id === ids[0])?.label : undefined
  return <details name="dashboard-filter" className="relative min-w-0">
    <summary className="flex min-h-10 cursor-pointer items-center justify-between gap-2 rounded-ctl border border-input-line px-3 text-small">
      <span className="truncate">{title} · {ids.length ? label || ids.length : all}</span><ChevronDown aria-hidden className="size-4 shrink-0" />
    </summary>
    <fieldset className="absolute left-0 z-10 mt-1 max-h-72 w-full min-w-48 space-y-1 overflow-y-auto rounded-ctl border border-line bg-surface p-2 shadow-pop">
      <legend className="sr-only">{title}</legend>
      <button type="button" className={buttonClass({ kind: 'ghost', size: 's' })} onClick={() => onChange([])}>{all}</button>
      {options.map(option => <label key={option.id} className="flex cursor-pointer items-start gap-2 rounded-ctl p-2 text-small hover:bg-hover">
        <input type="checkbox" checked={ids.includes(option.id)} onChange={e => onChange(e.target.checked
          ? [...ids, option.id] : ids.filter(id => id !== option.id))} />
        {option.label}
      </label>)}
      {children}
    </fieldset>
  </details>
}

export function DashboardFilters({ selection, onChange, reset }: {
  selection: Selection; onChange: (value: Selection) => void; reset: () => void
}) {
  const points = usePoints('')
  const sources = useDashboardSources()
  const pointList = points.data?.pages.flatMap(p => p.items) ?? []
  const names = new Map(pointList.map(p => [p.id, p.name]))
  const available = (sources.data ?? []).filter(s => !selection.point_ids.length || selection.point_ids.includes(s.point_id))

  return <section aria-label="Фильтры дашборда" className="grid gap-3 rounded-sheet border border-line bg-surface p-4 sm:grid-cols-2 xl:grid-cols-[1fr_1fr_auto_auto_auto] xl:items-end">
    <Choices title="Точки" all="Все точки" ids={selection.point_ids} options={pointList.map(p => ({ id: p.id, label: p.name + ' — ' + p.address }))}
      onChange={ids => onChange({ ...selection, point_ids: ids,
        source_ids: ids.length && sources.data ? selection.source_ids.filter(id => sources.data.some(s => s.id === id && ids.includes(s.point_id))) : selection.source_ids })}>
      {points.isPending && <output>Загружаем точки…</output>}
      {points.error && <button className={buttonClass({ size: 's' })} onClick={() => void points.refetch()}>Повторить загрузку точек</button>}
      {points.hasNextPage && <button className={buttonClass({ size: 's' })} disabled={points.isFetchingNextPage} onClick={() => void points.fetchNextPage()}>Ещё точки</button>}
    </Choices>
    <Choices title="Источники" all="Все источники" ids={selection.source_ids}
      options={available.map(s => ({ id: s.id, label: s.name + ' · ' + (names.get(s.point_id) ?? s.point_id) }))}
      onChange={ids => onChange({ ...selection, source_ids: ids })}>
      {sources.isPending && <output>Загружаем источники…</output>}
      {sources.error && <button className={buttonClass({ size: 's' })} onClick={() => void sources.refetch()}>Повторить загрузку источников</button>}
      {sources.isSuccess && !available.length && <p className="p-2 text-small text-ink-2">Нет источников для выбора</p>}
    </Choices>
    {(['date_from', 'date_to'] as const).map(key => <label key={key} className="flex min-h-10 items-center gap-2 rounded-ctl border border-input-line px-3 text-small">
      {key === 'date_from' ? 'С' : 'По'}
      <input className="min-w-0 flex-1 bg-transparent" type="date" aria-label={key === 'date_from' ? 'Начало периода' : 'Конец периода'}
        value={selection[key]} onChange={e => { if (e.target.value) onChange({ ...selection, [key]: e.target.value }) }} />
    </label>)}
    <button type="button" className={buttonClass({ kind: 'ghost' })} onClick={reset}><RotateCcw aria-hidden className="size-4" />Сбросить</button>
  </section>
}
