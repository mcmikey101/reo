import { ArrowLeft, ArrowRight, LayoutDashboard } from 'lucide-react'
import { useEffect } from 'react'
import { Link, useSearchParams } from 'react-router'

import { readSelection, selectionParams, useDashboard, useDashboardSources, useSelectedReviews } from '../api/dashboard'
import { buttonClass } from '../components/button'
import { EmptyState } from '../components/EmptyState'
import { PageHeader } from '../components/PageHeader'
import { paths } from '../paths'
import { DashboardFilters } from './dashboard/DashboardFilters'
import { DashboardMetrics } from './dashboard/DashboardMetrics'

function SelectedReviews({ params }: { params: string }) {
  const reviews = useSelectedReviews(params)
  return <>
    <PageHeader title="Отзывы" actions={<Link className={buttonClass()} to={paths.dashboard + '?' + params}><ArrowLeft aria-hidden className="size-4" />К дашборду</Link>} />
    {reviews.isPending && <output>Загружаем отзывы…</output>}
    {reviews.error && <div role="alert">{reviews.error.message} <button className={buttonClass()} onClick={() => void reviews.refetch()}>Повторить</button></div>}
    {reviews.data && <section className="rounded-sheet border border-line bg-surface p-5">
      <h2 className="text-widget">Последние отзывы выборки</h2>
      <p className="my-2 text-small text-ink-2">Показано {reviews.data.items.length} из {reviews.data.total}</p>
      <ul>{reviews.data.items.map(r => <li key={r.id} className="space-y-1 border-t border-line py-3">
        <p className="font-semibold">{r.point.name}</p>
        <p className="text-small text-ink-2">{r.date} · {r.rating === null ? 'Без оценки' : r.rating + ' из 5'}</p>
        <p>{r.text || 'Без текста'}</p>
      </li>)}</ul>
    </section>}
  </>
}

export function DashboardPage() {
  const [search, setSearch] = useSearchParams()
  const urlSelection = readSelection(search)
  const valid = !!urlSelection.date_from && urlSelection.date_from <= urlSelection.date_to
  const showReviews = search.get('view') === 'reviews' && valid
  const sources = useDashboardSources(!showReviews)
  const { point_ids: pointIds, source_ids: sourceIds } = urlSelection
  const checkSources = !showReviews && pointIds.length > 0 && sourceIds.length > 0
  const availableSources = sources.data
  const selectedSourceIds = checkSources && availableSources
    ? sourceIds.filter(id => availableSources.some(source => source.id === id && pointIds.includes(source.point_id)))
    : sourceIds
  const selection = { ...urlSelection, source_ids: selectedSourceIds }
  const params = selectionParams(selection).toString()
  const removedSources = selectedSourceIds.length !== sourceIds.length
  useEffect(() => {
    if (removedSources) setSearch(params, { replace: true })
  }, [params, removedSources, setSearch])

  const waitingForSources = checkSources && sources.isPending
  const dashboard = useDashboard(params, valid && !showReviews && !waitingForSources)
  if (showReviews) return <SelectedReviews params={params} />

  return <>
    <PageHeader title="Дашборд" description="Показатели по выбранным точкам, источникам и периоду"
      actions={valid && !waitingForSources && dashboard.data && dashboard.data.kpis.reviews_count > 0 &&
        <Link className={buttonClass()} to={'?' + selectionParams(dashboard.data.filters) + '&view=reviews'}>
          Открыть отзывы <ArrowRight aria-hidden className="size-4" />
        </Link>} />
    <DashboardFilters selection={selection} sources={sources} onChange={next => setSearch(selectionParams(next), { replace: true })}
      reset={() => setSearch({}, { replace: true })} />
    {!valid ? <p role="alert">Проверьте период. Начальная дата должна быть не позже конечной.</p> :
      waitingForSources || dashboard.isPending ? <output>Загружаем показатели…</output> :
      dashboard.isError ? <div role="alert" className="rounded-sheet border border-line bg-surface p-5">
        <p className="mb-3">Не удалось загрузить дашборд. {dashboard.error.message}</p>
        <button className={buttonClass()} onClick={() => void dashboard.refetch()}>Повторить</button>
      </div> : dashboard.data.kpis.reviews_count === 0 ?
        <EmptyState icon={LayoutDashboard} title="Данных для анализа пока нет" text="В этой выборке нет отзывов. Измените точки, источники или период." /> :
        <DashboardMetrics data={dashboard.data} />}
  </>
}
