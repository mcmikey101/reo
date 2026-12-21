import { http, HttpResponse } from 'msw'

import type { Account } from '../api/auth'
import type { Settings, SettingsUpdate } from '../api/settings'
import { API_URL } from '../api/client'

export function authHandlers() {
  const organizations = new Map<string, Settings['organization']>()
  const accounts = new Map<string, { account: Account; password: string }>()
  let current: Account | null = null

  function error(status: number, code: string, message: string) {
    return HttpResponse.json({ error: { code, message, details: null } }, { status })
  }

  return [
    http.post(API_URL + '/auth/register', async ({ request }) => {
      const input = await request.json() as { name: string; organization_name: string; email: string; password: string }
      const email = input.email.toLowerCase()
      if (accounts.has(email)) return error(409, 'email_already_exists', 'Этот email уже зарегистрирован')
      const account = { id: crypto.randomUUID(), email, name: input.name }
      organizations.set(account.id, { name: input.organization_name, industry: null })
      accounts.set(email, { account, password: input.password })
      return HttpResponse.json(account, { status: 201 })
    }),
    http.post(API_URL + '/auth/login', async ({ request }) => {
      const input = await request.json() as { email: string; password: string }
      const user = accounts.get(input.email.toLowerCase())
      if (!user || user.password !== input.password) return error(401, 'invalid_credentials', 'Неверный email или пароль')
      current = user.account
      return HttpResponse.json(current)
    }),
    http.post(API_URL + '/auth/logout', () => {
      current = null
      return new HttpResponse(null, { status: 204 })
    }),
    http.all(API_URL + '/*', async ({ request }) => {
      const path = new URL(request.url).pathname
      if (path === '/health' || request.method === 'OPTIONS') return
      if (!current) return error(401, 'unauthorized', 'Войдите в аккаунт')
      if (path === '/auth/me') return HttpResponse.json(current)
      if (path === '/settings') {
        const account = current
        const organization = organizations.get(account.id)!
        if (request.method === 'PATCH') {
          const changes = await request.json() as SettingsUpdate
          if (changes.profile) account.name = changes.profile.name
          Object.assign(organization, changes.organization)
        }
        return HttpResponse.json({ profile: { name: account.name, email: account.email }, organization })
      }
    }),
  ]
}
