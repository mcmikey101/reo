import { ArrowRight, LayoutDashboard } from 'lucide-react'
import { useEffect } from 'react'
import { Link, useSearchParams } from 'react-router'

import { readSelection, selectionParams, useDashboard, useDashboardSources } from '../api/dashboard'
import { buttonClass } from '../components/button'
import { EmptyState } from '../components/EmptyState'
import { PageHeader } from '../components/PageHeader'
import { DashboardFilters } from './dashboard/DashboardFilters'
import { DashboardMetrics } from './dashboard/DashboardMetrics'
import { Problems } from './dashboard/Problems'
import { SelectedReviews } from './dashboard/SelectedReviews'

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
  const forecast = dashboard.data?.forecast
  const hasModelSeries = forecast?.trend.available || forecast?.seasonality.available || forecast?.prediction.available

  return <>
    <div className={showReviews ? 'flex min-w-0 flex-col gap-4 2xl:pr-120' : 'flex min-w-0 flex-col gap-4'}>
      <PageHeader title="Дашборд" description="Показатели по выбранным точкам, источникам и периоду"
        actions={valid && !waitingForSources && dashboard.data && dashboard.data.kpis.reviews_count > 0 &&
          <Link className={buttonClass()} to={'?' + selectionParams(dashboard.data.filters) + '&view=reviews'} preventScrollReset>
            Открыть отзывы <ArrowRight aria-hidden className="size-4" />
          </Link>} />
      <DashboardFilters selection={selection} sources={sources} onChange={next => setSearch(selectionParams(next), { replace: true })}
        reset={() => setSearch({}, { replace: true })} />
      {!valid ? <p role="alert">Проверьте период. Начальная дата должна быть не позже конечной.</p> :
        waitingForSources || dashboard.isPending ? <output>Загружаем показатели…</output> :
        dashboard.isError ? <div role="alert" className="rounded-sheet border border-line bg-surface p-5">
          <p className="mb-3">Не удалось загрузить дашборд. {dashboard.error.message}</p>
          <button className={buttonClass()} onClick={() => void dashboard.refetch()}>Повторить</button>
        </div> : dashboard.data.kpis.reviews_count === 0 && !hasModelSeries ?
          <EmptyState icon={LayoutDashboard} title="Данных для анализа пока нет" text="В этой выборке нет отзывов. Измените точки, источники или период." /> :
          <>
            <DashboardMetrics data={dashboard.data} />
            {!showReviews && <Problems key={params} params={params} weeks={dashboard.data.weekly.map(w => w.week_start)} />}
          </>}
    </div>
    {showReviews && <SelectedReviews selection={params} search={search} />}
  </>
}
