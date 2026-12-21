import { http, HttpResponse } from 'msw'

import type { Account } from '../api/auth'
import { API_URL } from '../api/client'

export function authHandlers() {
  const accounts = new Map<string, { account: Account; password: string }>()
  let current: Account | null = null

  function error(status: number, code: string, message: string) {
    return HttpResponse.json({ error: { code, message, details: null } }, { status })
  }

  return [
    http.post(API_URL + '/auth/register', async ({ request }) => {
      const input = await request.json() as { name: string; email: string; password: string }
      const email = input.email.toLowerCase()
      if (accounts.has(email)) return error(409, 'email_already_exists', 'Этот email уже зарегистрирован')
      const account = { id: crypto.randomUUID(), email, name: input.name }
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
    http.all(API_URL + '/*', ({ request }) => {
      const path = new URL(request.url).pathname
      if (path === '/health' || request.method === 'OPTIONS') return
      if (!current) return error(401, 'unauthorized', 'Войдите в аккаунт')
      if (path === '/auth/me') return HttpResponse.json(current)
    }),
  ]
}
