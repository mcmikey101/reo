import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { API_URL } from '../../api/client'
import type { Source } from '../../api/sources'
import { demoImportPoint } from '../../mocks/csvImport'
import { server } from '../../mocks/node'
import { renderApp } from '../../test/render'

const otherPoint = { ...demoImportPoint, id: 'other-point', name: 'Арбат' }
const card = 'https://yandex.com/maps/org/akademiya_kofe/106159432918/reviews/'
const path = API_URL + '/sources'
const base: Source = {
  id: 'source-1', point_id: demoImportPoint.id, name: 'Яндекс Карты', url: card, platform: 'yandex_maps',
  kind: 'parser', status: 'collecting', reviews_count: 0, last_collected_at: null, last_error: null,
  analysis: { status: 'pending', error: null },
}
const list = (items: Source[]) => HttpResponse.json({ items, total: items.length, limit: 50, offset: 0 })

describe('Сбор отзывов с площадки', () => {
  beforeEach(() => {
    server.use(http.get(API_URL + '/points', () => HttpResponse.json({
      items: [demoImportPoint, otherPoint], total: 2, limit: 50, offset: 0,
    })))
  })

  it('возвращается с дашборда к выбранной точке', async () => {
    const user = userEvent.setup()
    renderApp('/sources')
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Точка' }), otherPoint.id)
    await user.click(screen.getByRole('link', { name: 'Дашборд' }))
    await screen.findByRole('heading', { name: 'Дашборд' })
    await user.click(screen.getByRole('link', { name: 'Источники' }))
    expect(await screen.findByRole('combobox', { name: 'Точка' })).toHaveValue(otherPoint.id)
  })

  it('подключает выбранную точку и отслеживает сбор и автоматический анализ', async () => {
    const user = userEvent.setup()
    let connected = false
    const payload = vi.fn<(body: unknown) => void>()
    let progressRequests = 0
    server.use(
      http.get(path, ({ request }) => list(connected && new URL(request.url).searchParams.get('point_id') === otherPoint.id
        ? [{ ...base, point_id: otherPoint.id, status: 'ok', reviews_count: 4,
          analysis: { status: progressRequests < 2 ? 'running' : 'done', error: null } }] : [])),
      http.post(path, async ({ request }) => {
        payload(await request.json())
        connected = true
        return HttpResponse.json({ ...base, point_id: otherPoint.id }, { status: 201 })
      }),
      http.get(API_URL + '/reviews', ({ request }) => {
        expect(new URL(request.url).searchParams.get('source_ids')).toBe(base.id)
        const statuses = ++progressRequests === 1
          ? ['done', 'pending', 'pending', 'pending'] : ['done', 'skipped', 'done', 'pending']
        return HttpResponse.json({
          items: statuses.map((status, i) => ({ id: String(i), analysis_status: status })),
          total: statuses.length,
        })
      }),
    )
    renderApp('/sources')
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Точка' }), otherPoint.id)
    await user.type(await screen.findByRole('textbox', { name: /Ссылка на организацию/ }), card)
    await user.click(screen.getByRole('button', { name: 'Подключить и собрать' }))
    expect(payload).toHaveBeenCalledWith({ point_id: otherPoint.id, url: card, platform: 'yandex_maps' })
    expect(await screen.findByText('Идёт сбор')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Собрать сейчас' })).not.toBeInTheDocument()
    expect(await screen.findByText('Сбор завершён', {}, { timeout: 5000 })).toBeInTheDocument()
    expect(await screen.findByText('Идёт анализ')).toBeInTheDocument()
    expect(await screen.findByText('Завершено 1 из 4 отзывов')).toBeVisible()
    const progress = screen.getByRole('progressbar', { name: 'Прогресс анализа отзывов' })
    expect(progress).toHaveAttribute('value', '1')
    expect(await screen.findByText('Завершено 3 из 4 отзывов', {}, { timeout: 5000 })).toBeVisible()
    expect(await screen.findByText('Анализ завершён', {}, { timeout: 5000 })).toBeInTheDocument()
    expect(progress).toHaveAttribute('value', '4')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Точка' }), demoImportPoint.id)
    expect(await screen.findByRole('button', { name: 'Подключить и собрать' })).toBeInTheDocument()
    expect(screen.queryByText('Сохранено отзывов: 4')).not.toBeInTheDocument()
  }, 15000)

  it('повторяет анализ после ошибки отдельным запросом, сохраняя результат сбора', async () => {
    const user = userEvent.setup()
    const ready: Source = { ...base, status: 'ok', reviews_count: 4,
      analysis: { status: 'error', error: 'Ошибка ML' } }
    const retry = vi.fn<() => void>()
    const collect = vi.fn<() => void>()
    let started = false
    server.use(
      http.get(path, () => list([started ? { ...ready, analysis: { status: 'done', error: null } } : ready])),
      http.post(path + '/' + base.id + '/analysis', () => {
        retry()
        started = true
        return HttpResponse.json({ ...ready, analysis: { status: 'running', error: null } }, { status: 202 })
      }),
      http.post(path + '/' + base.id + '/collect', () => {
        collect()
        return new HttpResponse(null, { status: 500 })
      }),
    )
    renderApp('/sources')
    expect(await screen.findByText('Ошибка ML')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Повторить анализ' }))
    expect(await screen.findByText('Идёт анализ')).toBeVisible()
    expect(await screen.findByText('Анализ завершён', {}, { timeout: 5000 })).toBeVisible()
    expect(screen.getByText('Сохранено отзывов: 4')).toBeVisible()
    expect(retry).toHaveBeenCalledTimes(1)
    expect(collect).not.toHaveBeenCalled()
  }, 10000)

  it('дожидается анализа после повторного сбора, когда API ещё показывает предыдущую ошибку', async () => {
    const user = userEvent.setup()
    const failedAnalysis: Source = { ...base, status: 'ok', reviews_count: 4,
      analysis: { status: 'error', error: 'Ошибка ML' } }
    let collectionStarted = false
    let collectionPolls = 0
    server.use(
      http.get(path, () => list([collectionStarted && ++collectionPolls >= 2
        ? { ...failedAnalysis, analysis: { status: 'done', error: null } }
        : failedAnalysis])),
      http.post(path + '/' + base.id + '/collect', () => {
        collectionStarted = true
        return HttpResponse.json({ ...failedAnalysis, status: 'collecting' }, { status: 202 })
      }),
    )

    renderApp('/sources')
    await user.click(await screen.findByRole('button', { name: 'Собрать сейчас' }))
    await screen.findByText('Идёт сбор')
    await screen.findByText('Сбор завершён', {}, { timeout: 5000 })
    expect(screen.getByText('Ошибка ML')).toBeVisible()
    expect(await screen.findByText('Анализ завершён', {}, { timeout: 8000 })).toBeVisible()
    expect(screen.queryByText('Ошибка ML')).not.toBeInTheDocument()
  }, 15000)

  it('показывает причину ошибки, допускает повтор и исправление ссылки без создания второго источника', async () => {
    const user = userEvent.setup()
    const failed = { ...base, status: 'error' as const, last_error: 'Карточка не найдена' }
    const patch = vi.fn<(body: unknown) => void>()
    server.use(
      http.get(path, () => list([failed])),
      http.post(path + '/' + base.id + '/collect', () => HttpResponse.json({
        error: { code: 'collection_busy', message: 'Обработчики заняты', details: null },
      }, { status: 503 })),
      http.patch(path + '/' + base.id, async ({ request }) => {
        patch(await request.json())
        return HttpResponse.json(base, { status: 202 })
      }),
    )
    renderApp('/sources')
    expect(await screen.findByText('Карточка не найдена')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Повторить сбор' }))
    expect(await screen.findByText('Обработчики заняты')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Исправить ссылку' }))
    const input = screen.getByRole('textbox', { name: /Ссылка на организацию/ })
    const url = 'https://yandex.ru/maps/-/CXDDb01V'
    await user.clear(input)
    await user.type(input, url)
    await user.click(screen.getByRole('button', { name: 'Сохранить и повторить сбор' }))
    expect(await screen.findByText('Идёт сбор')).toBeInTheDocument()
    expect(patch).toHaveBeenCalledWith({ url })
  })

  it('продолжает опрос после временной ошибки API и показывает итог сбора', async () => {
    let requests = 0
    server.use(http.get(path, () => {
      requests++
      if (requests === 1) return list([base])
      if (requests === 2) return HttpResponse.json({
        error: { code: 'unavailable', message: 'Временная ошибка чтения статуса', details: null },
      }, { status: 503 })
      return list([{ ...base, status: 'error', last_error: 'Карточка не найдена' }])
    }))

    renderApp('/sources')
    expect(await screen.findByText('Идёт сбор')).toBeInTheDocument()
    expect(await screen.findByText('Временная ошибка чтения статуса', {}, { timeout: 5000 })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Повторить сбор' }, { timeout: 5000 })).toBeEnabled()
    expect(screen.getByText('Карточка не найдена')).toBeInTheDocument()
  }, 12000)

  it('требует выбрать точку вручную, если точка из ссылки недоступна', async () => {
    server.use(http.get(`${API_URL}/points/missing-point`, () => HttpResponse.json({
      error: { code: 'not_found', message: 'Точка не найдена', details: null },
    }, { status: 404 })))
    const user = userEvent.setup()
    renderApp('/sources?point_id=missing-point&source=yandex_maps')

    expect(await screen.findByText('Не удалось загрузить точку по ссылке.')).toBeInTheDocument()
    const selector = screen.getByRole('combobox', { name: 'Точка' })
    expect(selector).toHaveValue('')
    expect(screen.queryByRole('button', { name: 'Подключить и собрать' })).not.toBeInTheDocument()
    await user.selectOptions(selector, otherPoint.id)
    expect(await screen.findByRole('button', { name: 'Подключить и собрать' })).toBeVisible()
  })

  it('различает CSV и приостановленную площадку и оставляет импорт доступным', async () => {
    server.use(http.get(path, () => list([
      { ...base, status: 'paused' },
      { ...base, id: 'csv', kind: 'csv', name: 'Импорт CSV', url: null, platform: null, status: 'ok', analysis: null },
    ])))
    renderApp('/sources')
    expect(await screen.findByText('Сбор приостановлен')).toBeInTheDocument()
    const section = within(screen.getByRole('region', { name: 'Источники точки' }))
    expect(section.getByText('Импорт завершён')).toBeInTheDocument()
    expect(section.queryByRole('button', { name: /собрать|сбор/i })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Импорт CSV' })).toBeEnabled()
  })
})

