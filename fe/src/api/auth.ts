import type { QueryClient } from '@tanstack/react-query'

import { saveLastImportReport } from '../state/lastImportReport'
import { apiGet, apiRequest, invalidateRequests } from './client'

export interface Account {
  id: string
  name: string
  email: string
}

export const sessionKey = ['session'] as const

export async function currentAccount(signal: AbortSignal) {
  return await apiGet('/auth/me', { signal }) as Account
}

export async function submitAccount(register: boolean, body: Record<string, string>) {
  return await apiRequest(register ? '/auth/register' : '/auth/login', { method: 'POST', body }) as Account
}

export function clearSession(client: QueryClient, notify = true) {
  invalidateRequests()
  client.clear()
  saveLastImportReport(client, null)
  if (!notify) return
  // Cookie общая для вкладок. Другим вкладкам нужно перечитать сессию.
  try { localStorage.setItem('reo.session-change', String(Date.now())) } catch { /* Хранилище отключено */ }
}
