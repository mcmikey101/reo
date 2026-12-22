// Моки API по контрактам из docs/. Работают в режиме npm run dev:mock и в тестах.
import { http, HttpResponse } from 'msw'

import { API_URL } from '../api/client'
import type { HealthResponse } from '../api/health'
import { readSelection } from '../api/dashboard'

export const healthyResponse: HealthResponse = { status: 'ok', db: 'ok', ml: 'ok' }

/**
 * Состояние /health в режиме моков задаётся параметром в адресе страницы:
 * ?health=db-error | ml-loading | ml-error | down. Без параметра всё работает.
 */
function healthScenario(): string | null {
  if (typeof window === 'undefined') return null
  return new URLSearchParams(window.location.search).get('health')
}

export const handlers = [
  http.post(API_URL + '/dashboard/problems', ({ request }) => HttpResponse.json({
    filters: readSelection(new URL(request.url).searchParams), total: 0, groups: [],
    status: 'insufficient_data', message: 'Недостаточно отрицательных отзывов с текстом.',
  })),
  http.post(API_URL + '/summary', ({ request }) => HttpResponse.json({
    filters: readSelection(new URL(request.url).searchParams), generated_at: new Date().toISOString(),
    total: 0, text_count: 0, status: 'insufficient_data', praise: [], complaints: [],
    conclusion: 'Недостаточно текстовых данных для суммаризации.',
  })),
  http.get(`${API_URL}/dashboard`, ({ request }) => HttpResponse.json({
    filters: readSelection(new URL(request.url).searchParams),
    kpis: { reviews_count: 0, processed_reviews_count: 0, ratings_count: 0, satisfaction_index: null,
      average_rating: null, positive_share_pct: null, negative_share_pct: null },
    sentiment_counts: { positive: 0, neutral: 0, negative: 0 }, weekly: [],
  })),
  http.get(`${API_URL}/health`, () => {
    switch (healthScenario()) {
      case 'down':
        return HttpResponse.error()
      case 'db-error':
        return HttpResponse.json<HealthResponse>({ ...healthyResponse, db: 'error' })
      case 'ml-loading':
        return HttpResponse.json<HealthResponse>({ ...healthyResponse, ml: 'loading' })
      case 'ml-error':
        return HttpResponse.json<HealthResponse>({ ...healthyResponse, ml: 'error' })
      default:
        return HttpResponse.json(healthyResponse)
    }
  }),
]
