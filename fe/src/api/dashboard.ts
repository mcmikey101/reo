import { useQuery } from '@tanstack/react-query'

import { ApiError, apiGet, apiRequest } from './client'

export interface Selection {
  point_ids: string[]
  source_ids: string[]
  date_from: string
  date_to: string
}

export function readSelection(params: URLSearchParams): Selection {
  const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Moscow' }).format(new Date())
  const end = params.get('date_to') || today
  const start = new Date(end + 'T00:00:00Z')
  start.setUTCDate(start.getUTCDate() - 29)
  return {
    point_ids: [...new Set(params.getAll('point_ids'))],
    source_ids: [...new Set(params.getAll('source_ids'))],
    date_from: params.get('date_from') || (Number.isFinite(start.getTime()) ? start.toISOString().slice(0, 10) : ''),
    date_to: end,
  }
}

export function selectionParams(selection: Selection) {
  const params = new URLSearchParams({ date_from: selection.date_from, date_to: selection.date_to })
  for (const id of selection.point_ids) params.append('point_ids', id)
  for (const id of selection.source_ids) params.append('source_ids', id)
  return params
}

export interface Dashboard {
  filters: Selection
  kpis: {
    reviews_count: number
    processed_reviews_count: number
    satisfaction_index: number | null
    average_rating: number | null
    ratings_count: number
    positive_share_pct: number | null
    negative_share_pct: number | null
  }
  sentiment_counts: { positive: number; neutral: number; negative: number }
  weekly: { week_start: string; processed_reviews_count: number; score_sum: number }[]
  forecast?: DashboardForecast
}

interface ForecastComponent {
  available: boolean
  reason: string | null
}

export interface DashboardForecast {
  reason: string | null
  history: { period: string; trend: number | null; seasonal: number | null }[]
  trend: ForecastComponent & { direction: 'up' | 'down' | 'flat' | null; change_per_period: number | null }
  seasonality: ForecastComponent & { period: number | null }
  prediction: ForecastComponent & { points: { period: string; index: number; lo: number; hi: number }[] }
}

function invalidResponse() {
  return new ApiError('API вернул данные в неожиданном формате', { kind: 'parse' })
}

const isCount = (n: unknown) => typeof n === 'number' && Number.isSafeInteger(n) && n >= 0
const nullableNumber = (n: unknown) => n === null || Number.isFinite(n)
const isPeriod = (period: unknown) => typeof period === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(period)
const isReason = (reason: unknown) => reason === null || typeof reason === 'string'
const isIndex = (n: unknown) => typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 100

function parseForecast(value: unknown): DashboardForecast | undefined {
  const data = value as Partial<DashboardForecast> | undefined
  if (!data || !data.trend || !data.seasonality || !data.prediction || !isReason(data.reason)) return
  const { trend, seasonality, prediction, history } = data
  if (![trend, seasonality, prediction].every(c => typeof c.available === 'boolean' && isReason(c.reason)) ||
      ![null, 'up', 'down', 'flat'].includes(trend.direction) || !nullableNumber(trend.change_per_period) ||
      !(seasonality.period === null || (isCount(seasonality.period) && seasonality.period > 0)) ||
      !Array.isArray(history) || !history.every(p => p && isPeriod(p.period) && nullableNumber(p.trend) && nullableNumber(p.seasonal)) ||
      !Array.isArray(prediction.points) || !prediction.points.every(p => p && isPeriod(p.period) &&
        isIndex(p.index) && isIndex(p.lo) && isIndex(p.hi) && p.lo <= p.index && p.index <= p.hi)) return
  return { reason: data.reason, trend, seasonality, prediction, history }
}

export const dashboardKey = ['dashboard'] as const

export function useDashboard(params: string, enabled: boolean) {
  return useQuery({
    queryKey: [...dashboardKey, 'metrics', params], enabled, retry: false,
    queryFn: async ({ signal }) => {
      const data = await apiGet('/dashboard?' + params, { signal }) as Dashboard | null
      const k = data?.kpis
      const counts = data?.sentiment_counts
      if (!data || !k || !counts || !Array.isArray(data.filters?.point_ids) || !Array.isArray(data.filters.source_ids) ||
        typeof data.filters.date_from !== 'string' || typeof data.filters.date_to !== 'string' ||
        ![k.reviews_count, k.processed_reviews_count, k.ratings_count, counts.positive, counts.negative, counts.neutral].every(isCount) ||
        ![k.satisfaction_index, k.average_rating, k.positive_share_pct, k.negative_share_pct].every(nullableNumber) ||
        !Array.isArray(data.weekly) || !data.weekly.every(w => w && typeof w.week_start === 'string' &&
          isCount(w.processed_reviews_count) && Number.isFinite(w.score_sum))) throw invalidResponse()
      return { ...data, forecast: parseForecast(data.forecast) }
    },
  })
}

export interface SourceOption { id: string; name: string; point_id: string }

export function useDashboardSources(enabled: boolean) {
  return useQuery({
    queryKey: [...dashboardKey, 'sources'], enabled, retry: false,
    queryFn: async ({ signal }) => {
      const sources: SourceOption[] = []
      let offset = 0
      for (;;) {
        const page = await apiGet('/sources?limit=200&offset=' + offset, { signal }) as { items: SourceOption[]; total: number } | null
        if (!page || !isCount(page.total) || !Array.isArray(page.items) ||
          !page.items.every(s => s && typeof s.id === 'string' && typeof s.point_id === 'string' && typeof s.name === 'string')) throw invalidResponse()
        sources.push(...page.items)
        offset += page.items.length
        if (offset >= page.total || !page.items.length) return sources
      }
    },
  })
}

export const sentiments = {
  positive: 'Позитивная',
  neutral: 'Нейтральная',
  negative: 'Негативная',
}
export type Sentiment = keyof typeof sentiments
const analysisStatuses = {
  pending: 'Ожидает анализа',
  done: 'Нет тональности',
  skipped: 'Анализ пропущен',
  error: 'Ошибка анализа',
}
type Review = {
  id: string
  text: string | null
  rating: number | null
  date: string
  point: { name: string }
  source: { name: string }
  sentiment: Sentiment | null
  analysis_status: keyof typeof analysisStatuses
  url: string | null
}

export function reviewSentiment(review: Review) {
  return review.sentiment === null ? analysisStatuses[review.analysis_status] : sentiments[review.sentiment]
}

export const reviewsPageSize = 10

export type ReviewTarget = { id: string } | { filters: Selection; review_ids: string[]; name: string }

export function useSelectedReviews(params: string, target?: ReviewTarget, offset = 0) {
  return useQuery({
    queryKey: [...dashboardKey, 'reviews', params, target, offset], retry: false,
    queryFn: async ({ signal }) => {
      const response = !target
        ? await apiGet('/reviews?' + params + '&limit=' + reviewsPageSize, { signal })
        : 'id' in target
          ? { items: [await apiGet('/reviews/' + encodeURIComponent(target.id), { signal })], total: 1 }
          : await apiRequest('/dashboard/problems/reviews', {
            method: 'POST', signal, body: { ...target.filters, review_ids: target.review_ids, offset, limit: reviewsPageSize },
          })
      const page = response as { items: Review[]; total: number } | null
      if (!page || !isCount(page.total) || !Array.isArray(page.items) || !page.items.every(r => r && typeof r.id === 'string' &&
        typeof r.date === 'string' && typeof r.point?.name === 'string' && typeof r.source?.name === 'string' &&
        (r.text === null || typeof r.text === 'string') && nullableNumber(r.rating) &&
        (r.sentiment === null || Object.hasOwn(sentiments, r.sentiment)) &&
        Object.hasOwn(analysisStatuses, r.analysis_status) && (r.url === null || typeof r.url === 'string'))) throw invalidResponse()
      return page
    },
  })
}
