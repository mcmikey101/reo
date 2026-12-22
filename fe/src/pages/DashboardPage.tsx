import { ArrowRight, LayoutDashboard } from 'lucide-react'
import { Link } from 'react-router'

import { selectionParams, useDashboard } from '../api/dashboard'
import { buttonClass } from '../components/button'
import { EmptyState } from '../components/EmptyState'
import { ExportButton } from '../components/ExportButton'
import { PageHeader } from '../components/PageHeader'
import { DashboardFilters } from './dashboard/DashboardFilters'
import { DashboardMetrics } from './dashboard/DashboardMetrics'
import { Problems } from './dashboard/Problems'
import { SelectedReviews } from './dashboard/SelectedReviews'
import { useAnalyticsSelection } from './dashboard/useAnalyticsSelection'

export function DashboardPage() {
  const { selection, search, params, sources, valid, showReviews, waitingForSources, change, reset } =
    useAnalyticsSelection({ allowReviewPanel: true })
  const dashboard = useDashboard(params, valid && !showReviews && !waitingForSources)
  const forecast = dashboard.data?.forecast
  const hasModelSeries = forecast?.trend.available || forecast?.seasonality.available || forecast?.prediction.available

  return <>
    <div className={showReviews ? 'flex min-w-0 flex-col gap-4 2xl:pr-120' : 'flex min-w-0 flex-col gap-4'}>
      <PageHeader title="Дашборд" description="Показатели по выбранным точкам, источникам и периоду"
        actions={valid && !waitingForSources && dashboard.data && <>
          <ExportButton key={params} format="XLSX" filters={dashboard.data.filters} />
          {dashboard.data.kpis.reviews_count > 0 &&
            <Link className={buttonClass()} to={'?' + selectionParams(dashboard.data.filters) + '&view=reviews'} preventScrollReset>
              Открыть отзывы <ArrowRight aria-hidden className="size-4" />
            </Link>}
        </>} />
      <DashboardFilters selection={selection} sources={sources} onChange={change} reset={reset} />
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
