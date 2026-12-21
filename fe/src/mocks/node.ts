// Моки в тестах (Vitest): подключаются в src/test/setup.ts
import { http, HttpResponse } from 'msw'
import { API_URL } from '../api/client'
import { setupServer } from 'msw/node'

import { handlers } from './handlers'
import { pointHandlers } from './points'
import { sourceHandlers } from './sources'

export const server = setupServer(
  http.get(API_URL + '/auth/me', () => HttpResponse.json({ id: 'test', name: 'Тест', email: 'test@example.org' })),
  http.get(API_URL + '/settings', () => HttpResponse.json({
    profile: { name: 'Тест', email: 'test@example.org' },
    organization: { name: 'Кафе', industry: null },
  })),
  ...handlers, ...pointHandlers(), ...sourceHandlers())
