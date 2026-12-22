import { skipToken, useMutation, useMutationState, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiRequest } from './client'
import type { Selection } from './dashboard'

export interface Thesis {
  method: 'generated' | 'extractive'
  text: string
  review_count: number
  quotes: { review_id: string; text: string }[]
}

export interface Summary {
  filters: Selection
  status: 'ok' | 'insufficient_data'
  generated_at: string
  total: number
  reason: string | null
  model_version: string | null
  excluded_count: number
  text_count: number
  omitted_count: number
  small_sample: boolean
  conclusion: string
  praise: Thesis[]
  complaints: Thesis[]
}

export interface ProblemGroup {
  name: string
  review_count: number
  share_pct: number
  review_ids: string[]
  weekly: { week_start: string; review_count: number }[]
}

interface Problems {
  filters: Selection
  total: number
  message: string | null
  groups: ProblemGroup[]
}

function validFilters(filters?: Selection) {
  return Array.isArray(filters?.point_ids) && Array.isArray(filters.source_ids) &&
    typeof filters.date_from === 'string' && typeof filters.date_to === 'string'
}

const summaryKey = ['last-summary'] as const

export function useSummary() {
  const client = useQueryClient()
  const { data } = useQuery<Summary>({ queryKey: summaryKey, queryFn: skipToken, gcTime: Infinity })
  const latest = useMutationState({
    filters: { mutationKey: summaryKey, exact: true },
    select: mutation => ({ status: mutation.state.status, error: mutation.state.error }),
  }).at(-1)
  const generation = useMutation({
    mutationKey: summaryKey,
    mutationFn: async (params: string) => {
      const result = await apiRequest('/summary?' + params, { method: 'POST', timeoutMs: 130_000 }) as Summary
      if (!validFilters(result?.filters) || typeof result.conclusion !== 'string' ||
        !Array.isArray(result.praise) || !Array.isArray(result.complaints) ||
        ![...result.praise, ...result.complaints].every(t => typeof t?.text === 'string' && Array.isArray(t.quotes) &&
          t.quotes.every(q => typeof q?.text === 'string' && typeof q.review_id === 'string'))) {
        throw new Error('Не удалось прочитать сводку.')
      }
      return result
    },
    onSuccess: result => { client.setQueryData(summaryKey, result) },
  })
  return { data, generate: generation.mutate, pending: latest?.status === 'pending', error: latest?.error }
}

export function useProblems(params: string) {
  return useQuery({
    queryKey: ['dashboard', 'problems', params], retry: false, staleTime: 60_000, refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const result = await apiRequest('/dashboard/problems?' + params, { method: 'POST', signal, timeoutMs: 130_000 }) as Problems
      if (!validFilters(result?.filters) || !Array.isArray(result.groups) ||
        !result.groups.every(g => typeof g?.name === 'string' && Number.isFinite(g.share_pct) &&
          Array.isArray(g.weekly) && g.weekly.every(w => typeof w?.week_start === 'string' && Number.isInteger(w.review_count)) &&
          Array.isArray(g.review_ids) && g.review_ids.length)) {
        throw new Error('Не удалось прочитать группы жалоб.')
      }
      return result
    },
  })
}
