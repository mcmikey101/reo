import { useCallback, useState } from 'react'
import { Link } from 'react-router'

import type { Dashboard, DashboardForecast } from '../../api/dashboard'
import { buttonClass } from '../../components/button'

const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })
const signed = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1, signDisplay: 'exceptZero' })
const shortDate = (date: string) => date.slice(8, 10) + '.' + date.slice(5, 7)
const display = (value: number | null) => value === null ? '—' : number.format(value)
const directionLabel = { up: 'Рост', down: 'Снижение', flat: 'Стабильно' }
const reasons: Readonly<Record<string, string>> = {
  history_too_short: 'Недостаточно данных: короткая история',
  too_sparse: 'Недостаточно данных: мало недель с обработанными отзывами',
  ml_unavailable: 'Сервис прогноза временно недоступен',
  forecast_date_out_of_range: 'Даты прогноза вне допустимого диапазона',
}

function modelNote(forecast: DashboardForecast | undefined, component: 'trend' | 'seasonality' | 'prediction') {
  if (!forecast) return 'Данные прогноза недоступны'
  const data = forecast[component]
  const reason = data.reason ?? forecast.reason
  return reason && Object.hasOwn(reasons, reason) ? reasons[reason] : 'Недостаточно данных'
}

function trendPath(values: (number | null)[]) {
  let previous = false
  return values.map((value, index) => {
    if (value === null) {
      previous = false
      return ''
    }
    const command = previous ? 'L' : 'M'
    previous = true
    return command + (index * 100 + 50) + ',' + (100 - value)
  }).join(' ')
}

type ChartProps = Pick<Dashboard, 'weekly' | 'forecast'> & {
  reviewLink: (filters?: Record<string, string>) => string
}

export function WeeklyChart({ weekly, forecast, reviewLink }: ChartProps) {
  const [table, setTable] = useState(false)
  const history = new Map(forecast?.history.map(point => [point.period, point]))
  const facts = weekly.map(week => ({
    date: week.week_start,
    count: week.processed_reviews_count,
    index: week.processed_reviews_count ? 50 * (1 + week.score_sum / week.processed_reviews_count) : null,
    trend: forecast?.trend.available ? history.get(week.week_start)?.trend ?? null : null,
    seasonal: forecast?.seasonality.available ? history.get(week.week_start)?.seasonal ?? null : null,
  }))
  const predictions = forecast?.prediction.available ? forecast.prediction.points : []
  const dates = [...facts.map(point => point.date), ...predictions.map(point => point.period)]
  const showTrend = facts.some(point => point.trend !== null)
  const showSeasonal = facts.some(point => point.seasonal !== null)
  const showPrediction = predictions.length > 0
  const showPlot = facts.some(point => point.index !== null) || showTrend || showPrediction || showSeasonal
  const seasonalScale = facts.reduce((max, point) => Math.max(max, Math.abs(point.seasonal ?? 0)), 1)
  const grid = { gridTemplateColumns: 'repeat(' + dates.length + ', minmax(0, 1fr))' }
  const initializePlotScroll = useCallback((plot: HTMLDivElement | null) => {
    if (plot && showPrediction) plot.scrollLeft = plot.scrollWidth - plot.clientWidth
  }, [showPrediction])

  function weekLink(date: string) {
    const end = new Date(date + 'T00:00:00Z')
    end.setUTCDate(end.getUTCDate() + 6)
    const lastDay = end.getUTCFullYear() > 9999 ? '9999-12-31' : end.toISOString().slice(0, 10)
    return reviewLink({ chart_date_from: date, chart_date_to: lastDay })
  }

  function predictionPoints(field: 'lo' | 'hi') {
    return predictions.map((point, index) => (facts.length + index) * 100 + 50 + ',' + (100 - point[field]))
  }

  const trend = forecast?.trend
  const seasonality = forecast?.seasonality
  return <section className="min-w-0 rounded-sheet border border-line bg-surface p-4 sm:p-5" aria-label="Недельная динамика">
    <header className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="text-widget">Индекс удовлетворённости</h2><p className="mt-1 text-small text-ink-2">По неделям · шкала от 0 до 100</p></div>
      <button type="button" className={buttonClass({ size: 's' })} onClick={() => setTable(!table)}>
        {table ? 'Показать график' : 'Показать таблицей'}
      </button>
    </header>
    {table ? <div className="max-h-80 overflow-auto">
      <table className="w-full whitespace-nowrap text-left text-small tabular-nums [&_td]:px-2 [&_th]:px-2">
        <thead><tr>
          <th scope="col">Начало недели</th><th scope="col">Обработано</th><th scope="col">Индекс</th>
          {showTrend && <th scope="col">Тренд</th>}{showSeasonal && <th scope="col">Сезонность, п.</th>}
          {showPrediction && <><th scope="col">Прогноз</th><th scope="col">Интервал 80%</th></>}
        </tr></thead>
        <tbody>
          {facts.map(p => <tr key={p.date} className="border-t border-line">
            <td className="py-2"><Link className="underline" to={weekLink(p.date)} preventScrollReset>{p.date}</Link></td>
            <td>{p.count}</td><td>{display(p.index)}</td>
            {showTrend && <td>{display(p.trend)}</td>}{showSeasonal && <td>{display(p.seasonal)}</td>}
            {showPrediction && <><td>—</td><td>—</td></>}
          </tr>)}
          {predictions.map(p => <tr key={p.period} className="border-t border-line bg-chart-1/5 text-chart-1">
            <td className="py-2">{p.period}</td><td>—</td><td>—</td>
            {showTrend && <td>—</td>}{showSeasonal && <td>—</td>}
            <td>{display(p.index)}</td><td>{display(p.lo)}–{display(p.hi)}</td>
          </tr>)}
        </tbody>
      </table>
    </div> : showPlot ? <>
      <ul className="mb-4 flex flex-wrap gap-x-4 gap-y-1 text-small text-ink-2">
        <li className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-chart-main" />Факт</li>
        {showTrend && <li className="flex items-center gap-1.5"><span className="w-4 border-t-2 border-chart-2" />Тренд</li>}
        {showPrediction && <>
          <li className="flex items-center gap-1.5"><span className="w-4 border-t-2 border-dashed border-chart-1" />Прогноз</li>
          <li className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-chart-1/20" />Интервал 80%</li>
        </>}
      </ul>
      <figure className="flex gap-2" aria-label="Индекс по неделям. Точные значения доступны в таблице.">
        <div aria-hidden className="relative mt-1 h-48 w-6 shrink-0 text-right text-axis text-ink-3">
          {[100, 75, 50, 25, 0].map(value => <span key={value} className="absolute right-0 -translate-y-1/2" style={{ top: (100 - value) + '%' }}>{value}</span>)}
        </div>
        <div ref={initializePlotScroll} className="min-w-0 flex-1 overflow-x-auto pt-1 pb-2">
          <div style={{ minWidth: dates.length * 54 }}>
            <div className="relative h-48">
              <div aria-hidden className="absolute inset-0 flex flex-col justify-between">
                {[100, 75, 50, 25, 0].map(value => <div key={value} className="border-t border-line" />)}
              </div>
              <div aria-hidden className="absolute inset-0 grid" style={grid}>
                {facts.map(p => <div key={p.date} className="flex items-end justify-center">
                  {p.index !== null && <div className="min-h-[2px] w-5 rounded-t bg-chart-main/85" style={{ height: p.index + '%' }} />}
                </div>)}
                {predictions.map(p => <div key={p.period} className="bg-chart-1/5" />)}
              </div>
              {(showTrend || showPrediction) && <svg className="pointer-events-none absolute inset-0 size-full" viewBox={'0 0 ' + dates.length * 100 + ' 100'}
                preserveAspectRatio="none" aria-hidden="true">
                {showPrediction && <>
                  <polygon points={[...predictionPoints('hi'), ...predictionPoints('lo').reverse()].join(' ')} className="fill-chart-1/18" />
                  <path d={trendPath([...facts.map(() => null), ...predictions.map(p => p.index)])}
                    fill="none" className="stroke-chart-1" strokeWidth="2" strokeDasharray="5 4" vectorEffect="non-scaling-stroke" />
                </>}
                {showTrend && <path d={trendPath(facts.map(p => p.trend))} fill="none" className="stroke-chart-2"
                  strokeWidth="2" vectorEffect="non-scaling-stroke" />}
              </svg>}
              <div className="absolute inset-0 grid" style={grid}>
                {facts.map(p => <Link key={p.date} to={weekLink(p.date)} preventScrollReset
                  className="relative rounded-ctl hover:bg-chart-main/5 focus-visible:z-10 focus-visible:-outline-offset-2"
                  aria-label={'Отзывы за неделю с ' + p.date}
                  title={p.date + ' · индекс ' + display(p.index) + ' · обработано ' + p.count}>
                  {p.trend !== null && p.trend >= 0 && p.trend <= 100 &&
                    <span aria-hidden className="pointer-events-none absolute left-1/2 size-1.5 -translate-1/2 rounded-full bg-chart-2"
                      style={{ top: (100 - p.trend) + '%' }} />}
                </Link>)}
                {predictions.map(p => <div key={p.period} className="relative" title={p.period + ' · прогноз ' + display(p.index) + ' · интервал 80% ' + display(p.lo) + '–' + display(p.hi)}>
                  <span aria-hidden className="absolute left-1/2 size-2 -translate-1/2 rounded-full border-2 border-chart-1 bg-surface"
                    style={{ top: (100 - p.index) + '%' }} />
                </div>)}
              </div>
            </div>
            <div className="mt-2 grid text-center text-axis text-ink-2" style={grid}>
              {dates.map((date, i) => <span key={date} className={i >= facts.length ? 'font-semibold text-chart-1' : undefined}>{shortDate(date)}</span>)}
            </div>
            {showSeasonal && <div className="mt-4 border-t border-line pt-3">
              <p className="sticky left-0 mb-2 w-fit text-small text-ink-2">Сезонное отклонение · пункты индекса</p>
              <div className="relative grid h-14" style={grid} aria-label="Сезонные отклонения относительно нуля">
                <div aria-hidden className="absolute inset-x-0 top-1/2 border-t border-chart-axis" />
                {facts.map(p => <div key={p.date} className="relative" title={p.date + ' · ' + (p.seasonal === null ? '—' : signed.format(p.seasonal))}>
                  {p.seasonal !== null && <div className="absolute left-1/2 min-h-px w-3 -translate-x-1/2 rounded-sm bg-chart-3"
                    style={{ [p.seasonal > 0 ? 'bottom' : 'top']: '50%', height: (Math.abs(p.seasonal) / seasonalScale * 50) + '%' }} />}
                </div>)}
              </div>
            </div>}
          </div>
        </div>
      </figure>
    </> : <p className="py-6 text-center text-small text-ink-2">За этот период нет обработанных отзывов с индексом.</p>}
    <dl className="mt-4 grid gap-3 border-t border-line pt-3 text-small sm:grid-cols-3">
      <div><dt className="font-semibold">Тренд</dt><dd className="text-ink-2">{showTrend && trend
        ? [trend.direction && directionLabel[trend.direction], trend.change_per_period !== null && signed.format(trend.change_per_period) + ' п. в неделю'].filter(Boolean).join(' · ') || 'Доступен'
        : modelNote(forecast, 'trend')}</dd></div>
      <div><dt className="font-semibold">Прогноз</dt><dd className="text-ink-2">{showPrediction
        ? predictions.length + ' недели · интервал 80%' : modelNote(forecast, 'prediction')}</dd></div>
      <div><dt className="font-semibold">Сезонность</dt><dd className="text-ink-2">{showSeasonal
        ? (seasonality?.period ? 'Цикл ' + seasonality.period + ' нед.' : 'Доступна') : modelNote(forecast, 'seasonality')}</dd></div>
    </dl>
  </section>
}
