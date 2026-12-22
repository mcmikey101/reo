import { fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { API_URL } from '../api/client'
import { server } from '../mocks/node'
import { renderApp } from '../test/render'

const downloads: string[] = []
const filters = { point_ids: ['p'], source_ids: [], date_from: '2026-11-02', date_to: '2026-12-13' }
const summary = {
  status: 'ok', filters, reason: null, model_version: 'test', total: 1, text_count: 1,
  excluded_count: 0, omitted_count: 0, generated_at: '2026-12-22T12:00:00Z', small_sample: true,
  conclusion: 'Вкусный кофе.', complaints: [],
  praise: [{ text: 'Кофе', review_count: 1, method: 'extractive', quotes: [{ review_id: '1', text: 'Вкусный кофе.' }] }],
}

beforeEach(() => {
  downloads.length = 0
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloads.push(this.download)
  })
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
})

afterEach(() => { vi.restoreAllMocks() })

it('скачивает показанную сводку после смены дат, сохраняет результат при ошибке и повторяет запрос', async () => {
  const user = userEvent.setup()
  let body: unknown
  server.use(http.post(API_URL + '/summary', () => HttpResponse.json(summary)),
    http.post(API_URL + '/summary/export.pdf', () =>
      HttpResponse.json({ error: { code: 'invalid', message: 'Ошибка выгрузки', details: null } }, { status: 422 }), { once: true }),
    http.post(API_URL + '/summary/export.pdf', async ({ request }) => {
      body = await request.json()
      return new HttpResponse('%PDF-test', { headers: {
        'Content-Type': 'application/pdf', 'Content-Disposition': 'attachment; filename="summary.pdf"',
      } })
    }))
  renderApp('/summary?point_ids=p&date_from=2026-11-02&date_to=2026-12-13')
  await user.click(await screen.findByText('Сформировать'))
  const pdf = await screen.findByText('Скачать PDF')
  fireEvent.change(screen.getByLabelText('Начало периода'), { target: { value: '2026-11-09' } })
  expect(await screen.findByText('Устарела.')).toBeVisible()
  await user.click(pdf)
  expect(await screen.findByRole('alert')).toHaveTextContent('Ошибка выгрузки')
  expect(downloads).toHaveLength(0)
  await user.click(pdf)
  await waitFor(() => expect(downloads).toEqual(['summary.pdf']))
  expect(body).toEqual(summary)
})

it('передаёт все фильтры в XLSX даже для пустой выборки', async () => {
  let query: URLSearchParams | undefined
  server.use(http.get(API_URL + '/dashboard/export.xlsx', ({ request }) => {
    query = new URL(request.url).searchParams
    return new HttpResponse('PK-test', { headers: {
      'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    } })
  }))
  renderApp('/dashboard?date_from=2026-11-02&date_to=2026-12-13&source_ids=a&source_ids=b')
  await userEvent.click(await screen.findByText('Скачать XLSX'))
  await waitFor(() => expect(downloads).toEqual(['reo-analysis-2026-11-02_2026-12-13.xlsx']))
  expect(query?.getAll('source_ids')).toEqual(['a', 'b'])
  expect(query?.get('date_from')).toBe(filters.date_from)
  expect(query?.get('date_to')).toBe(filters.date_to)
})

it('не предлагает PDF при нехватке данных', async () => {
  renderApp('/summary')
  await userEvent.click(await screen.findByText('Сформировать'))
  expect(await screen.findByText('Недостаточно данных')).toBeVisible()
  expect(screen.queryByText('Скачать PDF')).not.toBeInTheDocument()
})
