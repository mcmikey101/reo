import { focusManager, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { beforeEach, expect, it } from 'vitest'

import { API_URL } from '../api/client'
import { readSelection } from '../api/dashboard'
import { createQueryClient } from '../api/queryClient'
import { server } from '../mocks/node'
import { renderApp } from '../test/render'
import { Problems } from './dashboard/Problems'

const params = 'date_from=2026-11-02&date_to=2026-12-13'
const filters = readSelection(new URLSearchParams(params))
const review = {
  id: 'a', date: '2026-12-09', rating: 1, text: 'Ждали полчаса. Опоздали на встречу.',
  point: { name: 'Маяк' }, source: { name: 'CSV' }, sentiment: 'negative', analysis_status: 'done', url: null,
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
  HTMLDialogElement.prototype.close ??= function () { this.open = false }
})

it('открывает полный отзыв из цитаты и сохраняет устаревшую сводку при ошибке обновления', async () => {
  const user = userEvent.setup()
  server.use(http.post(API_URL + '/summary', () => HttpResponse.json({
    filters, total: 1, text_count: 1, small_sample: true, generated_at: '2026-12-22T12:00:00Z',
    status: 'ok', conclusion: 'Жалуются на ожидание.', praise: [],
    complaints: [{ text: 'Долго ждать', review_count: 1, quotes: [{ review_id: 'a', text: 'Ждали полчаса.' }] }],
  }), { once: true }), http.get(API_URL + '/reviews/a', () => HttpResponse.json(review)))
  renderApp('/summary?' + params)
  await user.click(await screen.findByRole('button', { name: 'Сформировать' }))
  await user.click(await screen.findByRole('button', { name: /Ждали полчаса/ }))
  expect(await screen.findByText(review.text)).toBeVisible()
  await user.click(screen.getByText('Закрыть'))
  fireEvent.change(screen.getByLabelText('Начало периода'), { target: { value: '2026-11-09' } })
  expect(await screen.findByText('Устарела.')).toBeVisible()
  await user.click(screen.getByRole('link', { name: 'Дашборд' }))
  await user.click(await screen.findByRole('link', { name: 'Суммаризация' }))
  expect(await screen.findByText('Устарела.')).toBeVisible()
  expect(screen.getByLabelText('Начало периода')).toHaveValue('2026-11-09')
  server.use(http.post(API_URL + '/summary', () => HttpResponse.error()))
  await user.click(screen.getByRole('button', { name: 'Обновить' }))
  expect(await screen.findByText(/Не удалось сформировать/)).toBeVisible()
  expect(screen.getByText('Долго ждать')).toBeVisible()
})

it('объясняет нехватку данных после ручного запуска', async () => {
  const user = userEvent.setup()
  renderApp('/summary')
  await user.click(await screen.findByRole('button', { name: 'Сформировать' }))
  expect(await screen.findByText(/Расширьте период/)).toBeVisible()
})

it('показывает ошибку генерации и повтор после возвращения на экран сводки', async () => {
  const user = userEvent.setup()
  let releaseResponse!: () => void
  const response = new Promise<void>(resolve => { releaseResponse = resolve })
  let requested = false
  server.use(http.post(API_URL + '/summary', async () => {
    requested = true
    await response
    return HttpResponse.json({ error: { code: 'unavailable', message: 'Сводка недоступна' } }, { status: 503 })
  }, { once: true }))

  renderApp('/summary?' + params)
  await user.click(await screen.findByRole('button', { name: 'Сформировать' }))
  try {
    await waitFor(() => expect(requested).toBe(true))
    await user.click(screen.getByRole('link', { name: 'Дашборд' }))
    await user.click(await screen.findByRole('link', { name: 'Суммаризация' }))
    expect(await screen.findByRole('button', { name: 'Формируем…' })).toBeDisabled()
  } finally {
    releaseResponse()
  }

  expect(await screen.findByRole('alert')).toHaveTextContent('Сводка недоступна')
  await user.click(screen.getByRole('button', { name: 'Повторить' }))
  expect(await screen.findByText(/Расширьте период/)).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

it('ждёт загрузки источников и передаёт одинаковые фильтры сводке и дашборду', async () => {
  const user = userEvent.setup()
  let releaseResponse!: () => void
  const response = new Promise<void>(resolve => { releaseResponse = resolve })
  const pointA = 'a0000000-0000-4000-8000-000000000201'
  const pointB = 'a0000000-0000-4000-8000-000000000202'
  const sourceA = 'f1b3c23e-6b62-43d8-9d4c-9a7fcebd3d18'
  const sourceB = 'f1b3c23e-6b62-43d8-9d4c-9a7fcebd3d19'
  const expected = { ...filters, point_ids: [pointB], source_ids: [sourceB] }
  let summaryFilters: typeof expected | undefined
  let dashboardFilters: typeof expected | undefined

  server.use(http.get(API_URL + '/points', () => HttpResponse.json({
    items: [{ id: pointB, name: 'Маяк', address: 'Москва', category: null, sources_count: 1,
      data_status: 'ready', created_at: '', updated_at: '' }], total: 1, limit: 50, offset: 0,
  })), http.get(API_URL + '/sources', async () => {
    await response
    return HttpResponse.json({ items: [
      { id: sourceA, name: 'Другой CSV', point_id: pointA },
      { id: sourceB, name: 'CSV Маяка', point_id: pointB },
    ], total: 2 })
  }), http.post(API_URL + '/summary', ({ request }) => {
    summaryFilters = readSelection(new URL(request.url).searchParams)
    return HttpResponse.json({ filters: summaryFilters, generated_at: '2026-12-22T12:00:00Z',
      total: 0, text_count: 0, status: 'insufficient_data', praise: [], complaints: [], conclusion: 'Нет текстов' })
  }), http.get(API_URL + '/dashboard', ({ request }) => {
    dashboardFilters = readSelection(new URL(request.url).searchParams)
    return HttpResponse.json({ filters: dashboardFilters,
      kpis: { reviews_count: 0, processed_reviews_count: 0, ratings_count: 0, satisfaction_index: null,
        average_rating: null, positive_share_pct: null, negative_share_pct: null },
      sentiment_counts: { positive: 0, neutral: 0, negative: 0 }, weekly: [] })
  }))

  const { router } = renderApp('/summary?' + params + '&source_ids=' + sourceA + '&source_ids=' + sourceB)
  try {
    await user.click(await screen.findByText(/Точки · Все точки/))
    await user.click(await screen.findByLabelText('Маяк — Москва'))
    expect(screen.getByRole('button', { name: 'Сформировать' })).toBeDisabled()
  } finally {
    releaseResponse()
  }

  await waitFor(() => expect(readSelection(new URLSearchParams(router.state.location.search))).toEqual(expected))
  await user.click(screen.getByRole('button', { name: 'Сформировать' }))
  expect(await screen.findByText('Нет текстов')).toBeVisible()
  expect(summaryFilters).toEqual(expected)
  await user.click(screen.getByRole('link', { name: 'Дашборд' }))
  await waitFor(() => expect(dashboardFilters).toEqual(expected))
})

it('передаёт фильтры и только идентификаторы группы, сохраняет даты при переходе к сводке', async () => {
  const user = userEvent.setup()
  let body: unknown
  server.use(http.get(API_URL + '/dashboard', () => HttpResponse.json({
    filters, kpis: { reviews_count: 8, processed_reviews_count: 2, ratings_count: 2, satisfaction_index: 0,
      average_rating: 1, negative_share_pct: 100, positive_share_pct: 0 },
    sentiment_counts: { negative: 2, positive: 0, neutral: 0 }, weekly: [
      { week_start: '2026-11-30', processed_reviews_count: 0, score_sum: 0 },
      { week_start: '2026-12-07', processed_reviews_count: 2, score_sum: -2 },
    ],
  })), http.post(API_URL + '/dashboard/problems', () => HttpResponse.json({
    filters, total: 8, groups: [{ name: 'Ожидание', review_ids: ['a', 'b'], share_pct: 25, review_count: 2,
      weekly: [{ week_start: '2026-12-07', review_count: 2 }] }],
  })), http.post(API_URL + '/dashboard/problems/reviews', async ({ request }) => {
    body = await request.json()
    return HttpResponse.json({ total: 1, items: [review] })
  }))
  const { router } = renderApp('/dashboard?' + params)
  const weeks = within(await screen.findByRole('list', { name: 'Отзывы по неделям' })).getAllByRole('listitem')
  expect(weeks[0]).toHaveTextContent(/^030\.11$/)
  expect(weeks[1]).toHaveTextContent(/^207\.12$/)
  await user.click(screen.getByRole('button', { name: /Отзывы группы/ }))
  expect(await screen.findByText(review.text)).toBeVisible()
  expect(body).toEqual({ ...filters, review_ids: ['a', 'b'], offset: 0, limit: 10 })
  await user.click(screen.getByText('Закрыть'))
  await user.click(screen.getByRole('link', { name: 'Суммаризация' }))
  expect(router.state.location.search).toBe('?' + params)
})

it('обновляет группы вручную после возврата фокуса к вкладке', async () => {
  const user = userEvent.setup()
  const client = createQueryClient()
  const queryKey = ['dashboard', 'problems', params]
  let calls = 0
  server.use(http.post(API_URL + '/dashboard/problems', () => HttpResponse.json({
    filters, total: 8, groups: [], message: 'Ответ ' + ++calls,
  })))

  render(<QueryClientProvider client={client}><Problems params={params} weeks={[]} /></QueryClientProvider>)
  expect(await screen.findByText('Ответ 1')).toBeVisible()
  try {
    act(() => focusManager.setFocused(false))
    client.setQueryData(queryKey, previous => previous, { updatedAt: Date.now() - 61_000 })
    expect(client.getQueryCache().find({ queryKey })?.isStale()).toBe(true)
    await act(async () => focusManager.setFocused(true))
    expect(client.isFetching({ queryKey })).toBe(0)
    expect(calls).toBe(1)

    await user.click(screen.getByRole('button', { name: 'Обновить группы' }))
    expect(await screen.findByText('Ответ 2')).toBeVisible()
  } finally {
    act(() => focusManager.setFocused(undefined))
  }
})
