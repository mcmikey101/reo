import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { API_URL } from '../../api/client'
import { readSelection, type Dashboard } from '../../api/dashboard'
import { demoImportPoint, demoImportResult } from '../../mocks/csvImport'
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
  beforeEach(() => {
    HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
    HTMLDialogElement.prototype.close ??= function () { this.open = false }
  })

  it('показывает факт, тренд, сезонность и границы прогноза по данным API', async ({ onTestFinished }) => {
    const user = userEvent.setup()
    const scrollWidth = vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockReturnValue(324)
    const clientWidth = vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(270)
    onTestFinished(() => {
      scrollWidth.mockRestore()
      clientWidth.mockRestore()
    })
    server.use(http.get(API_URL + '/dashboard', ({ request }) => {
      const data = result(new URL(request.url).searchParams)
      data.forecast = {
        reason: null,
        history: [
          { period: '2026-11-23', trend: 52, seasonal: -3 },
          { period: '2026-11-30', trend: 53, seasonal: 2 },
        ],
        trend: { available: true, reason: null, direction: 'up', change_per_period: 1 },
        seasonality: { available: true, reason: null, period: 52 },
        prediction: { available: true, reason: null, points: [
          { period: '2026-12-14', index: 56, lo: 49, hi: 63 },
          { period: '2026-12-21', index: 57, lo: 48, hi: 66 },
          { period: '2026-12-28', index: 58, lo: 47, hi: 67 },
          { period: '2027-01-04', index: 59, lo: 46, hi: 68 },
        ] },
      }
      return HttpResponse.json(data)
    }))
    renderApp('/dashboard?' + interval)
    const chart = within(await screen.findByRole('region', { name: 'Недельная динамика' }))
    const plotScrollLeft = () => chart.getByRole('figure').querySelector('.overflow-x-auto')?.scrollLeft
    expect(plotScrollLeft()).toBe(54)
    expect(chart.getByText('Факт')).toBeVisible()
    expect(chart.getByText('Интервал 80%')).toBeVisible()
    expect(chart.getByText('Рост · +1 п. в неделю')).toBeVisible()
    expect(chart.getByText('Цикл 52 нед.')).toBeVisible()
    expect(chart.getByRole('link', { name: 'Отзывы за неделю с 2026-11-23' })).toBeVisible()
    expect(chart.queryByRole('link', { name: 'Отзывы за неделю с 2026-12-14' })).not.toBeInTheDocument()
    await user.click(chart.getByRole('button', { name: 'Показать таблицей' }))
    expect(chart.getByRole('row', { name: '2026-11-23 1 0 52 -3 — —' })).toBeVisible()
    expect(chart.getByRole('row', { name: '2026-11-30 0 — 53 2 — —' })).toBeVisible()
    expect(chart.getByRole('row', { name: '2026-12-14 — — — — 56 49–63' })).toBeVisible()
    await user.click(chart.getByRole('button', { name: 'Показать график' }))
    expect(plotScrollLeft()).toBe(54)
  })

  it.each(['history_too_short', 'ml_unavailable'])('сохраняет факт при недоступной модели (%s)', async reason => {
    server.use(http.get(API_URL + '/dashboard', ({ request }) => {
      const data = result(new URL(request.url).searchParams)
      data.forecast = {
        reason: reason === 'ml_unavailable' ? reason : null, history: [],
        trend: { available: false, reason, direction: null, change_per_period: null },
        seasonality: { available: false, reason, period: null },
        prediction: { available: false, reason, points: [] },
      }
      return HttpResponse.json(data)
    }))
    renderApp('/dashboard?' + interval)
    const chart = within(await screen.findByRole('region', { name: 'Недельная динамика' }))
    expect(chart.getByRole('link', { name: 'Отзывы за неделю с 2026-11-23' })).toBeVisible()
    expect(chart.getAllByText(reason === 'ml_unavailable' ? 'Сервис прогноза временно недоступен' : /Недостаточно данных/)).toHaveLength(3)
    expect(chart.queryByText('Интервал 80%')).not.toBeInTheDocument()
  })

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
    expect(screen.getByRole('link', { name: 'Отзывы' }).closest('dt')?.nextElementSibling).toHaveTextContent('2')

    await user.click(screen.getByRole('link', { name: 'Открыть отзывы' }))
    await screen.findByText('Показано 0 из 0')
    const params = new URLSearchParams(queries[0])
    expect(Object.fromEntries(params)).toMatchObject({ point_ids: demoImportPoint.id, source_ids: sourceId,
      date_from: '2026-11-24', date_to: '2026-12-08' })
    await user.click(screen.getByRole('link', { name: 'К дашборду' }))
    expect(router.state.location.search).toContain('source_ids=' + sourceId)
    expect(await screen.findByLabelText('Начало периода')).toHaveValue('2026-11-24')
  })

  it('открывает отзывы по тональности и неделе, листает страницы и возвращает базовый период', async () => {
    const user = userEvent.setup()
    const queries: URLSearchParams[] = []
    let unavailable = true
    server.use(
      http.get(API_URL + '/dashboard', ({ request }) => HttpResponse.json(result(new URL(request.url).searchParams))),
      http.get(API_URL + '/reviews', ({ request }) => {
        const params = new URL(request.url).searchParams
        queries.push(params)
        if (unavailable) return new HttpResponse(null, { status: 503 })
        const offset = Number(params.get('offset'))
        return HttpResponse.json({
          items: [{ id: String(offset), text: 'Текст отзыва', date: '2026-11-25', rating: 2,
            point: { name: 'Точка' }, source: { name: 'Яндекс Карты' }, sentiment: 'negative',
            analysis_status: 'done', url: 'https://example.com/review' }],
          total: 11,
        })
      }),
    )
    const { router } = renderApp('/dashboard?' + interval + '&source_ids=' + sourceId)
    await user.click(await screen.findByRole('link', { name: 'Доля негатива' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить отзывы')
    unavailable = false
    await user.click(screen.getByRole('button', { name: 'Повторить' }))
    await screen.findByText('Точка · Яндекс Карты')
    expect(screen.getByText('2026-11-25 · 2 из 5 · Негативная')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Открыть оригинал' })).toHaveAttribute('href', 'https://example.com/review')
    await user.click(screen.getByRole('link', { name: 'Следующая' }))
    await screen.findByText('Показано 11–11 из 11')
    expect(Object.fromEntries(queries.at(-1)!)).toMatchObject({
      sentiment: 'negative', offset: '10', limit: '10', source_ids: sourceId,
    })
    await user.click(screen.getByRole('link', { name: 'К дашборду' }))
    expect(router.state.location.search).toBe('?' + interval + '&source_ids=' + sourceId)
    await user.click(await screen.findByRole('link', { name: 'Отзывы за неделю с 2026-11-23' }))
    await screen.findByText('Точка · Яндекс Карты')
    expect(Object.fromEntries(queries.at(-1)!)).toMatchObject({
      chart_date_from: '2026-11-23', chart_date_to: '2026-11-29',
      date_from: '2026-11-24', date_to: '2026-12-08', source_ids: sourceId,
    })
    expect(queries.at(-1)!.has('sentiment')).toBe(false)
  })

  it('сохраняет таблицу и прокрутку дашборда при открытии и закрытии панели', async () => {
    const user = userEvent.setup()
    server.use(
      http.get(API_URL + '/dashboard', ({ request }) => HttpResponse.json(result(new URL(request.url).searchParams))),
      http.get(API_URL + '/reviews', () => HttpResponse.json({ items: [], total: 0 })),
    )
    const { router } = renderApp('/dashboard?' + interval)
    await user.click(await screen.findByRole('button', { name: 'Показать таблицей' }))
    const table = screen.getByRole('table')
    const week = within(table).getByRole('link', { name: '2026-11-23' })

    await user.click(week)
    const panel = await screen.findByRole('dialog', { name: 'Отзывы по выборке' })
    expect(await within(panel).findByText('В этой выборке нет отзывов.')).toBeVisible()
    expect(router.state.preventScrollReset).toBe(true)
    await user.click(within(panel).getByRole('link', { name: 'К дашборду' }))
    expect(panel).not.toBeInTheDocument()
    expect(screen.getByRole('table')).toBe(table)
    expect(router.state.preventScrollReset).toBe(true)

    await user.click(week)
    const reopened = await screen.findByRole('dialog', { name: 'Отзывы по выборке' })
    fireEvent(reopened, new Event('cancel', { cancelable: true }))
    await waitFor(() => expect(reopened).not.toBeInTheDocument())
    expect(screen.getByRole('table')).toBe(table)
    expect(router.state.preventScrollReset).toBe(true)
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

  it('сбрасывает несовместимый источник, когда список загружается после смены точки', async () => {
    const user = userEvent.setup()
    const otherPoint = { ...demoImportPoint, id: 'a0000000-0000-4000-8000-000000000202', name: 'Зерно на Арбате' }
    const requests: URLSearchParams[] = []
    let respond!: () => void
    const pending = new Promise<void>(resolve => { respond = resolve })
    server.use(
      http.get(API_URL + '/dashboard', ({ request }) => {
        const query = new URL(request.url).searchParams
        requests.push(query)
        const data = result(query)
        if (query.has('point_ids') && query.has('source_ids')) data.kpis.reviews_count = 0
        return HttpResponse.json(data)
      }),
      http.get(API_URL + '/points', () => HttpResponse.json({
        items: [demoImportPoint, otherPoint], offset: 0, limit: 50, total: 2,
      })),
      http.get(API_URL + '/sources', async () => {
        await pending
        return HttpResponse.json({ items: [{ id: sourceId, point_id: demoImportPoint.id, name: 'Импорт CSV' }], total: 1 })
      }),
    )
    const { router } = renderApp('/dashboard?' + interval + '&source_ids=' + sourceId)
    try {
      await screen.findByText('Средний рейтинг')
      await user.click(screen.getByText('Точки · Все точки'))
      await user.click(await screen.findByRole('checkbox', { name: /Зерно на Арбате/ }))
      expect(screen.getByText('Загружаем показатели…')).toBeInTheDocument()
    } finally { respond() }

    await screen.findByText('Средний рейтинг')
    await waitFor(() => {
      expect(router.state.location.search).toContain('point_ids=' + otherPoint.id)
      expect(router.state.location.search).not.toContain('source_ids=')
    })
    expect(screen.getByText('Источники · Все источники')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Отзывы' }).closest('dt')?.nextElementSibling).toHaveTextContent('8')
    expect(requests.filter(query => query.get('point_ids') === otherPoint.id).map(query => query.get('source_ids'))).toEqual([null])
  })

  it('обновляет показатели и источники при возврате после импорта CSV', async () => {
    const user = userEvent.setup()
    const source = {
      id: sourceId, point_id: demoImportPoint.id, kind: 'csv', name: 'Импорт CSV', platform: null, url: null,
      status: 'ok', reviews_count: demoImportResult.imported, last_collected_at: null, last_error: null,
    }
    let imported = false
    server.use(
      http.get(API_URL + '/dashboard', ({ request }) => {
        const data = result(new URL(request.url).searchParams)
        data.kpis.reviews_count = imported ? demoImportResult.imported : 0
        return HttpResponse.json(data)
      }),
      http.get(API_URL + '/points', () => HttpResponse.json({ items: [demoImportPoint], offset: 0, limit: 50, total: 1 })),
      http.get(API_URL + '/sources', () => HttpResponse.json({ items: imported ? [source] : [], total: imported ? 1 : 0 })),
      http.post(API_URL + '/imports/csv', () => {
        imported = true
        return HttpResponse.json(demoImportResult, { status: 201 })
      }),
    )
    const { router } = renderApp('/dashboard?' + interval)
    await screen.findByText('Данных для анализа пока нет')
    await user.click(screen.getByText('Источники · Все источники'))
    await screen.findByText('Нет источников для выбора')
    await user.click(screen.getByRole('link', { name: 'Источники' }))
    await user.click(await screen.findByRole('button', { name: 'Импорт CSV' }))
    const dialog = within(screen.getByRole('dialog', { name: 'Импорт отзывов из CSV' }))
    await dialog.findByRole('option', { name: /Зерно на Тверской/ })
    await user.selectOptions(dialog.getByRole('combobox'), demoImportPoint.id)
    await user.upload(dialog.getByLabelText('CSV-файл'),
      new File(['date,text,rating\n2026-12-06,Хороший кофе,5'], 'reviews.csv', { type: 'text/csv' }))
    await user.click(dialog.getByRole('button', { name: 'Импортировать' }))
    await screen.findByRole('region', { name: 'Импорт завершён' })

    await router.navigate(-1)
    await screen.findByText('Средний рейтинг')
    expect(screen.getByRole('link', { name: 'Отзывы' }).closest('dt')?.nextElementSibling).toHaveTextContent('3')
    await user.click(screen.getByText('Источники · Все источники'))
    expect(await screen.findByRole('checkbox', { name: /Импорт CSV/ })).toBeInTheDocument()
  })
})
