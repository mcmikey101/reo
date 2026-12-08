import { http, HttpResponse } from 'msw'

import { API_URL } from '../api/client'
import type { Source } from '../api/sources'

export function sourceHandlers() {
  const sources = new Map<string, Source>()
  const jobs = new Map<string, number>()
  const analyses = new Map<string, number>()
  const path = API_URL + '/sources'
  const error = (status: number, code: string, message: string) =>
    HttpResponse.json({ error: { code, message, details: null } }, { status })

  function start(source: Source, status: number) {
    source.status = 'collecting'
    source.last_error = null
    sources.set(source.id, source)
    jobs.set(source.id, Date.now())
    return HttpResponse.json(source, { status })
  }

  return [
    http.get(path, ({ request }) => {
      const params = new URL(request.url).searchParams
      const pointId = params.get('point_id')
      const offset = Number(params.get('offset') ?? 0)
      const limit = Number(params.get('limit') ?? 50)
      const items = [...sources.values()].filter((s) => !pointId || s.point_id === pointId)
      for (const source of items) {
        const time = jobs.get(source.id)
        if (time !== undefined && Date.now() - time >= 1500) {
          jobs.delete(source.id)
          source.status = 'ok'
          source.last_collected_at ??= new Date().toISOString()
          source.reviews_count = 3
          if (source.analysis?.status === 'pending') {
            analyses.set(source.id, Date.now())
            source.analysis = { status: 'running', error: null }
          }
        }
        const analysisStartedAt = analyses.get(source.id)
        if (analysisStartedAt !== undefined && Date.now() - analysisStartedAt >= 1500) {
          analyses.delete(source.id)
          source.analysis = { status: 'done', error: null }
        }
      }
      return HttpResponse.json({ items: items.slice(offset, offset + limit), total: items.length, limit, offset })
    }),
    http.post(path, async ({ request }) => {
      const { point_id, url } = await request.json() as { point_id: string; url: string }
      if ([...sources.values()].some((s) => s.point_id === point_id)) return error(409, 'source_exists', 'Площадка уже подключена')
      if (!/^https:\/\/yandex\.(ru|com)\/maps\//.test(url)) return error(422, 'validation_error', 'Укажите ссылку на Яндекс Карты')
      return start({ id: crypto.randomUUID(), point_id, url, name: 'Яндекс Карты', kind: 'parser', platform: 'yandex_maps',
        status: 'collecting', reviews_count: 0, last_collected_at: null, last_error: null,
        analysis: { status: 'pending', error: null } }, 201)
    }),
    http.post(path + '/:id/collect', ({ params }) => {
      const source = sources.get(String(params.id))
      return source ? start(source, 202) : error(404, 'not_found', 'Источник не найден')
    }),
    http.post(path + '/:id/analysis', ({ params }) => {
      const source = sources.get(String(params.id))
      if (!source) return error(404, 'not_found', 'Источник не найден')
      if (!source.reviews_count || source.analysis?.status === 'done') return HttpResponse.json(source)
      if (!analyses.has(source.id)) analyses.set(source.id, Date.now())
      source.analysis = { status: 'running', error: null }
      return HttpResponse.json(source, { status: 202 })
    }),
    http.get(API_URL + '/reviews', ({ request }) => {
      const id = new URL(request.url).searchParams.get('source_ids') ?? ''
      const source = sources.get(id)
      const statuses = source?.analysis?.status === 'done' ? ['done', 'done', 'skipped'] : ['done', 'pending', 'pending']
      const items = source?.reviews_count
        ? statuses.map((status, i) => ({ id: id + i, analysis_status: status })) : []
      return HttpResponse.json({ items, total: items.length, offset: 0, limit: 200 })
    }),
  ]
}

