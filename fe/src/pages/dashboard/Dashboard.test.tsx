import { fireEvent, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import { API_URL } from '../../api/client'
import { readSelection, type Dashboard } from '../../api/dashboard'
import { demoImportPoint } from '../../mocks/csvImport'
import { server } from '../../mocks/node'
import { renderApp } from '../../test/render'

const sourceId = '26ec26f7-7a38-4698-ae88-726c17bfe873'
const interval = 'date_from=2026-11-24&date_to=2026-12-08'
function result(q: URLSearchParams): Dashboard {
  return {
    filters: readSelection(q),
    kpis: { reviews_count: q.has('source_ids') ? 2 : 8, processed_reviews_count: 1, ratings_count: 0,
      average_rating: null, satisfaction_index: 0, negative_share_pct: 100, positive_share_pct: 0 },
    sentiment_counts: { positive: 0, negative: 1, neutral: 0 },
    weekly: [{ week_start: '2026-11-23', processed_reviews_count: 1, score_sum: -1 },
      { week_start: '2026-11-30', processed_reviews_count: 0, score_sum: 0 }],
  }
}

describe('Дашборд по общей выборке', () => {
  it('сохраняет фильтры для графика, показателей и перехода к отзывам', async () => {
    const user = userEvent.setup()
    const queries: string[] = []
    server.use(
      http.get(API_URL + '/dashboard', ({ request }) => HttpResponse.json(result(new URL(request.url).searchParams))),
      http.get(API_URL + '/points', () => HttpResponse.json({ items: [demoImportPoint], offset: 0, limit: 50, total: 1 })),
      http.get(API_URL + '/sources', () => HttpResponse.json({ items: [{ id: sourceId, point_id: demoImportPoint.id, name: 'Импорт CSV' }], total: 1 })),
      http.get(API_URL + '/reviews', ({ request }) => {
        queries.push(new URL(request.url).search)
        return HttpResponse.json({ items: [], total: 0 })
      }),
    )
    const { router } = renderApp('/dashboard?' + interval)
    await screen.findByText('Средний рейтинг')
    expect(screen.getByText('Средний рейтинг').nextElementSibling).toHaveTextContent('—')
    await user.click(screen.getByText('Точки · Все точки'))
    await user.click(await screen.findByRole('checkbox', { name: /^Зерно/ }))
    await user.click(screen.getByText('Источники · Все источники'))
    await user.click(await screen.findByRole('checkbox', { name: /Импорт CSV/ }))
    await user.click(screen.getByRole('button', { name: 'Показать таблицей' }))
    const table = within(screen.getByRole('table'))
    expect(table.getByRole('row', { name: '2026-11-23 1 0' })).toBeInTheDocument()
    expect(table.getByRole('row', { name: '2026-11-30 0 —' })).toBeInTheDocument()
    expect(screen.getByText('Отзывы', { selector: 'dt' }).nextElementSibling).toHaveTextContent('2')

    await user.click(screen.getByRole('link', { name: 'Открыть отзывы' }))
    await screen.findByText('Показано 0 из 0')
    const params = new URLSearchParams(queries[0])
    expect(Object.fromEntries(params)).toMatchObject({ point_ids: demoImportPoint.id, source_ids: sourceId,
      date_from: '2026-11-24', date_to: '2026-12-08' })
    await user.click(screen.getByRole('link', { name: 'К дашборду' }))
    expect(router.state.location.search).toContain('source_ids=' + sourceId)
    expect(await screen.findByLabelText('Начало периода')).toHaveValue('2026-11-24')
  })

  it('обрабатывает ошибку запроса, повтор, пустую выборку и обратный интервал', async () => {
    const user = userEvent.setup()
    let failed = true
    const requests: string[] = []
    server.use(http.get(API_URL + '/dashboard', ({ request }) => {
      requests.push(request.url)
      if (failed) return new HttpResponse(null, { status: 503 })
      const data = result(new URL(request.url).searchParams)
      data.kpis.reviews_count = 0
      return HttpResponse.json(data)
    }))
    renderApp('/dashboard?' + interval)
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить дашборд')
    failed = false
    await user.click(screen.getByRole('button', { name: 'Повторить' }))
    await screen.findByText('Данных для анализа пока нет')
    fireEvent.change(screen.getByLabelText('Начало периода'), { target: { value: '2026-12-11' } })
    expect(await screen.findByRole('alert')).toHaveTextContent('Проверьте период')
    expect(requests).toHaveLength(2)
    fireEvent.change(screen.getByLabelText('Конец периода'), { target: { value: '2026-12-12' } })
    await screen.findByText('Данных для анализа пока нет')
    expect(requests.at(-1)).toContain('date_from=2026-12-11&date_to=2026-12-12')
  })
})
