import { fireEvent, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { beforeEach, expect, it } from 'vitest'

import { API_URL } from '../api/client'
import { readSelection } from '../api/dashboard'
import { server } from '../mocks/node'
import { renderApp } from '../test/render'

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
