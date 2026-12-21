import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { sessionKey, type Account } from './auth'
import { apiGet, apiRequest } from './client'

export interface Settings {
  profile: Pick<Account, 'name' | 'email'>
  organization: { name: string; industry: string | null }
}

export interface SettingsUpdate {
  profile?: { name: string }
  organization?: Partial<Settings['organization']>
}

const settingsKey = ['settings'] as const

export function useSettings() {
  return useQuery({
    queryKey: settingsKey,
    queryFn: async ({ signal }) => await apiGet('/settings', { signal }) as Settings,
    retry: false,
  })
}

export function useUpdateSettings() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (body: SettingsUpdate) =>
      await apiRequest('/settings', { method: 'PATCH', body }) as Settings,
    onSuccess(data) {
      void client.cancelQueries({ queryKey: settingsKey })
      client.setQueryData(settingsKey, data)
      client.setQueryData<Account>(sessionKey, account => account && { ...account, ...data.profile })
    },
  })
}
