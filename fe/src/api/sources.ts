import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError, apiGet, apiRequest } from './client'
import { dashboardKey } from './dashboard'
import { pointsKey } from './points'

export const sourceStatuses = {
  checking: 'Проверяем ссылку',
  collecting: 'Идёт сбор',
  ok: 'Сбор завершён',
  error: 'Ошибка сбора',
  paused: 'Сбор приостановлен',
}

export const analysisStatuses = {
  pending: 'Ожидает анализа',
  running: 'Идёт анализ',
  done: 'Анализ завершён',
  error: 'Ошибка анализа',
}

interface SourceAnalysis {
  status: keyof typeof analysisStatuses
  error: string | null
}

export interface Source {
  id: string
  point_id: string
  kind: 'csv' | 'parser'
  platform: string | null
  name: string
  url: string | null
  status: keyof typeof sourceStatuses
  reviews_count: number
  last_collected_at: string | null
  last_error: string | null
  analysis: SourceAnalysis | null
}

export const sourcesKey = ['sources'] as const
const listKey = (pointId: string) => [...sourcesKey, pointId] as const
export const collecting = (source: Source) => source.status === 'checking' || source.status === 'collecting'

function analysisActive(source: Source) {
  return source.analysis?.status === 'running' ||
    (source.analysis?.status === 'pending' && source.reviews_count > 0 && source.status !== 'paused')
}

export function useSourceAnalysisProgress(source: Source) {
  const running = source.analysis?.status === 'running'
  return useQuery({
    queryKey: ['source-analysis-progress', source.id, source.reviews_count],
    enabled: running,
    refetchInterval: running ? 2000 : false,
    retry: false,
    queryFn: async ({ signal }) => {
      const seen = new Set<string>()
      let completed = 0
      let offset = 0
      let total: number
      do {
        const params = new URLSearchParams({
          source_ids: source.id, date_from: '0001-01-01', date_to: '9999-12-31',
          limit: '200', offset: String(offset),
        })
        const page = await apiGet('/reviews?' + params, { signal }) as {
          items?: { id: string; analysis_status: string }[]
          total?: number
        } | null
        if (!page || typeof page.total !== 'number' || !Number.isSafeInteger(page.total) || page.total < 0 ||
          !Array.isArray(page.items)) throw new ApiError('Некорректный ответ API отзывов', { kind: 'parse' })
        total = page.total
        for (const review of page.items) {
          if (!review || typeof review.id !== 'string' || !['pending', 'done', 'skipped', 'error'].includes(review.analysis_status)) {
            throw new ApiError('Неизвестное состояние обработки отзыва', { kind: 'parse' })
          }
          if (!seen.has(review.id) && (review.analysis_status === 'done' || review.analysis_status === 'skipped')) completed++
          seen.add(review.id)
        }
        offset += page.items.length
        if (!page.items.length) break
      } while (offset < total)

      // Состав отзывов может измениться во время сбора. Дождись следующего опроса для точного счётчика.
      return seen.size === total && total === source.reviews_count ? completed : null
    },
  })
}

function parseSource(value: unknown): Source {
  const s = value as Partial<Source> | null
  if (s && typeof s.id === 'string' && typeof s.point_id === 'string' && typeof s.name === 'string' &&
      (s.kind === 'csv' || s.kind === 'parser') && typeof s.status === 'string' && Object.hasOwn(sourceStatuses, s.status) &&
      typeof s.reviews_count === 'number' && Number.isSafeInteger(s.reviews_count) && s.reviews_count >= 0 &&
      (s.platform === null || typeof s.platform === 'string') && (s.url === null || typeof s.url === 'string') &&
      (s.last_collected_at === null || typeof s.last_collected_at === 'string') &&
      (s.last_error === null || typeof s.last_error === 'string') &&
      (s.analysis === null || (s.analysis && Object.hasOwn(analysisStatuses, s.analysis.status) &&
        (s.analysis.error === null || typeof s.analysis.error === 'string')))) return s as Source
  throw new ApiError('Некорректный ответ API источников', { kind: 'parse' })
}

export function useSources(pointId: string) {
  const client = useQueryClient()
  return useQuery({
    queryKey: listKey(pointId),
    enabled: Boolean(pointId),
    retry: false,
    refetchOnMount: 'always',
    queryFn: async ({ signal }) => {
      const page = await apiGet('/sources?' + new URLSearchParams({ point_id: pointId }), { signal })
      if (!page || typeof page !== 'object' || !('items' in page) || !Array.isArray(page.items)) {
        throw new ApiError('Некорректный список источников', { kind: 'parse' })
      }
      const sources = page.items.map(parseSource)
      const previous = client.getQueryData<Source[]>(listKey(pointId))
      if (previous?.some(collecting) && !sources.some(collecting)) void client.invalidateQueries({ queryKey: pointsKey })
      if (previous?.some(old => sources.some(source => source.id === old.id &&
        (source.reviews_count !== old.reviews_count || source.analysis?.status !== old.analysis?.status)))) {
        void client.invalidateQueries({ queryKey: dashboardKey })
      }
      return sources
    },
    refetchInterval: ({ state }) => {
      const { error } = state
      if (error !== null && !(error instanceof ApiError &&
        (error.kind === 'network' || error.kind === 'timeout' || (error.status ?? 0) >= 500))) return false
      if (state.data?.some(source => collecting(source) || analysisActive(source))) return 2000
      // Пока повторный анализ ждёт обработчика, API может возвращать предыдущую ошибку.
      if (state.data?.some(source => source.status === 'ok' && source.reviews_count > 0 &&
        source.analysis?.status === 'error')) return 5000
      return false
    },
  })
}

type SourceAction = { action: 'connect'; url: string } | { action: 'collect' | 'analyze'; id: string } |
  { action: 'replace'; id: string; url: string }

export function useCollect(pointId: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (input: SourceAction) => {
      if (input.action === 'connect') {
        return parseSource(await apiRequest('/sources', {
          method: 'POST', body: { point_id: pointId, platform: 'yandex_maps', url: input.url },
        }))
      }
      const path = '/sources/' + encodeURIComponent(input.id)
      if (input.action === 'replace') {
        return parseSource(await apiRequest(path, { method: 'PATCH', body: { url: input.url } }))
      }
      const endpoint = input.action === 'analyze' ? '/analysis' : '/collect'
      return parseSource(await apiRequest(path + endpoint, { method: 'POST' }))
    },
    onSuccess: async (source) => {
      const key = listKey(source.point_id)
      await client.cancelQueries({ queryKey: key })
      client.setQueryData<Source[]>(key, (old = []) => [source, ...old.filter((s) => s.id !== source.id)])
      void client.invalidateQueries({ queryKey: pointsKey })
      void client.invalidateQueries({ queryKey: dashboardKey })
    },
    onError: (error) => {
      if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
        void client.invalidateQueries({ queryKey: listKey(pointId) })
      }
    },
  })
}
