import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError, apiGet, apiRequest } from './client'
import { pointsKey } from './points'

export const sourceStatuses = {
  checking: 'Проверяем ссылку',
  collecting: 'Идёт сбор',
  ok: 'Сбор завершён',
  error: 'Ошибка сбора',
  paused: 'Сбор приостановлен',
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
}

export const sourcesKey = ['sources'] as const
const listKey = (pointId: string) => [...sourcesKey, pointId] as const
export const collecting = (source: Source) => source.status === 'checking' || source.status === 'collecting'

function parseSource(value: unknown): Source {
  const s = value as Partial<Source> | null
  if (s && typeof s.id === 'string' && typeof s.point_id === 'string' && typeof s.name === 'string' &&
      (s.kind === 'csv' || s.kind === 'parser') && typeof s.status === 'string' && Object.hasOwn(sourceStatuses, s.status) &&
      typeof s.reviews_count === 'number' && Number.isSafeInteger(s.reviews_count) && s.reviews_count >= 0 &&
      (s.platform === null || typeof s.platform === 'string') && (s.url === null || typeof s.url === 'string') &&
      (s.last_collected_at === null || typeof s.last_collected_at === 'string') &&
      (s.last_error === null || typeof s.last_error === 'string')) return s as Source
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
      return sources
    },
    refetchInterval: ({ state }) => {
      if (!state.data?.some(collecting)) return false
      const { error } = state
      if (error === null) return 2000
      return error instanceof ApiError &&
        (error.kind === 'network' || error.kind === 'timeout' || (error.status ?? 0) >= 500) ? 2000 : false
    },
  })
}

type SourceAction = { action: 'connect'; url: string } | { action: 'collect'; id: string } |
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
      return parseSource(input.action === 'collect'
        ? await apiRequest(path + '/collect', { method: 'POST' })
        : await apiRequest(path, { method: 'PATCH', body: { url: input.url } }))
    },
    onSuccess: async (source) => {
      const key = listKey(source.point_id)
      await client.cancelQueries({ queryKey: key })
      client.setQueryData<Source[]>(key, (old = []) => [source, ...old.filter((s) => s.id !== source.id)])
      void client.invalidateQueries({ queryKey: pointsKey })
    },
    onError: (error) => {
      if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
        void client.invalidateQueries({ queryKey: listKey(pointId) })
      }
    },
  })
}

// /sources сообщает результат сбора. Статусы тональности доступны по каждому отзыву в /reviews.
export function useProcessing(source: Source) {
  return useQuery({
    queryKey: ['source-processing', source.id, source.reviews_count, source.last_collected_at],
    retry: false,
    queryFn: async ({ signal }) => {
      const counts = { pending: 0, done: 0, skipped: 0, error: 0 }
      const seen = new Set<string>()
      let offset = 0
      let total: number
      do {
        // Без date_from сервер ограничивает выборку последними 30 днями.
        const params = new URLSearchParams({ source_ids: source.id, date_from: '0001-01-01', limit: '200', offset: String(offset) })
        const page = await apiGet('/reviews?' + params, { signal }) as {
          items?: { id: string; analysis_status: keyof typeof counts }[]; total?: number
        } | null
        if (!page || !Array.isArray(page.items) || typeof page.total !== 'number') {
          throw new ApiError('Некорректный ответ API отзывов', { kind: 'parse' })
        }
        for (const review of page.items) {
          if (!review || typeof review.id !== 'string' || !Object.hasOwn(counts, review.analysis_status)) {
            throw new ApiError('Неизвестное состояние обработки отзыва', { kind: 'parse' })
          }
          if (!seen.has(review.id)) counts[review.analysis_status]++
          seen.add(review.id)
        }
        total = page.total
        offset += page.items.length
        if (!page.items.length) break
      } while (offset < total)
      return counts
    },
  })
}

