import { LoaderCircle, MapPin } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'

import { ApiError } from '../../api/client'
import { usePoint, usePoints } from '../../api/points'
import { analysisStatuses, collecting, sourceStatuses, useCollect, useSourceAnalysisProgress, useSources, type Source } from '../../api/sources'
import { buttonClass } from '../../components/button'
import { paths } from '../../paths'

const fieldClass = 'h-10 w-full rounded-ctl border border-input-line bg-surface px-3 text-body'
const smallButton = buttonClass({ size: 's' })
const dateFormat = new Intl.DateTimeFormat('ru-RU', { timeZone: 'Europe/Moscow', dateStyle: 'short', timeStyle: 'short' })

function AnalysisProgress({ source }: { source: Source }) {
  const progress = useSourceAnalysisProgress(source)
  const completed = source.analysis?.status === 'done' ? source.reviews_count : progress.data ?? undefined
  return (
    <div className="space-y-1">
      <progress aria-label="Прогресс анализа отзывов" max={source.reviews_count} value={completed}
        className="block h-2 w-full overflow-hidden rounded-full accent-accent" />
      {completed !== undefined && <p className="text-ink-2">Завершено {completed} из {source.reviews_count} отзывов</p>}
      {completed === undefined && progress.isError && <p className="text-ink-2">Счётчик временно недоступен</p>}
    </div>
  )
}

function PointSources({ pointId }: { pointId: string }) {
  const list = useSources(pointId)
  const collection = useCollect(pointId)
  const [url, setUrl] = useState('')
  const [editing, setEditing] = useState(false)
  const sources = list.data ?? []
  const platform = sources.find((source) => source.platform === 'yandex_maps')
  const canEdit = platform?.status === 'error' && !platform.last_collected_at && platform.reviews_count === 0
  const showForm = list.isSuccess && (!platform || (canEdit && editing))
  return (
    <div className="space-y-4">
      {list.isPending && <output>Загружаем источники…</output>}
      {list.error && <div role="alert">{list.error.message} <button type="button" className={smallButton} onClick={() => void list.refetch()}>Обновить источники</button></div>}
      {sources.map((source) => (
        <article key={source.id} className="space-y-3 rounded-ctl border border-line p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">{source.name}</h3>
            <output className="inline-flex items-center gap-1.5 rounded-full bg-surface-2 px-2.5 py-1 text-small">
              {collecting(source) && <LoaderCircle aria-hidden className="size-4 animate-spin text-warn-spinner" />}
              {source.kind === 'csv' && source.status === 'ok' ? 'Импорт завершён' : sourceStatuses[source.status]}
            </output>
          </div>
          {source.url && <p className="break-all text-small text-ink-2">{source.url}</p>}
          <p className="text-small">Сохранено отзывов: {source.reviews_count}
            {source.last_collected_at && <> · Последнее пополнение: {dateFormat.format(new Date(source.last_collected_at))} МСК</>}
          </p>
          {source.last_error && <p role="alert" className="text-small text-neg-ink">{source.last_error}</p>}
          {source.id === platform?.id && !collecting(source) && source.status !== 'paused' && (
            <div className="flex flex-wrap gap-2">
              <button type="button" className={smallButton} disabled={collection.isPending}
                onClick={() => { setEditing(false); collection.mutate({ action: 'collect', id: source.id }) }}>
                {source.status === 'error' ? 'Повторить сбор' : 'Собрать сейчас'}
              </button>
              {canEdit && !editing && <button type="button" className={smallButton} disabled={collection.isPending}
                onClick={() => { setUrl(source.url ?? ''); setEditing(true); collection.reset() }}>Исправить ссылку</button>}
            </div>
          )}
          {source.analysis && source.reviews_count > 0 && (
            <div className="space-y-2 border-t border-line pt-3 text-small">
              <output className="flex items-center gap-1.5">
                {source.analysis.status === 'running' && <LoaderCircle aria-hidden className="size-4 animate-spin text-warn-spinner" />}
                {analysisStatuses[source.analysis.status]}
              </output>
              {(source.analysis.status === 'running' || source.analysis.status === 'done') && <AnalysisProgress source={source} />}
              {source.analysis.error && <p role="alert" className="text-neg-ink">{source.analysis.error}</p>}
              {!collecting(source) && source.status !== 'paused' &&
                (source.analysis.status === 'pending' || source.analysis.status === 'error') && (
                <button type="button" className={smallButton} disabled={collection.isPending}
                  onClick={() => collection.mutate({ action: 'analyze', id: source.id })}>
                  {source.analysis.status === 'error' ? 'Повторить анализ' : 'Запустить анализ'}
                </button>
              )}
            </div>
          )}
        </article>
      ))}
      {showForm && (
        <form className="space-y-2" onSubmit={(event) => {
          event.preventDefault()
          if (!url.trim() || collection.isPending) return
          const input = platform
            ? { action: 'replace' as const, id: platform.id, url: url.trim() }
            : { action: 'connect' as const, url: url.trim() }
          collection.mutate(input, { onSuccess: () => { setEditing(false); setUrl('') } })
        }}>
          <label htmlFor="platform-url" className="block text-small font-semibold">Ссылка на организацию в Яндекс Картах</label>
          <div className="flex flex-wrap items-center gap-2">
            <input id="platform-url" type="url" required maxLength={2048} value={url} disabled={collection.isPending}
              className={fieldClass + ' min-w-0 sm:flex-1'} placeholder="https://yandex.ru/maps/org/…"
              onChange={(event) => { setUrl(event.target.value); collection.reset() }} />
            <button className={buttonClass({ kind: 'primary' })} disabled={!url.trim() || collection.isPending}>
              {editing ? 'Сохранить и повторить сбор' : 'Подключить и собрать'}
            </button>
            {editing && <button type="button" className={smallButton} disabled={collection.isPending} onClick={() => setEditing(false)}>Отмена</button>}
          </div>
        </form>
      )}
      {collection.error && <p role="alert" className="text-small text-neg-ink">
        {collection.error instanceof ApiError && collection.error.status === 422
          ? 'Укажите полную или короткую HTTPS-ссылку на карточку организации в Яндекс Картах.'
          : collection.error.message}
      </p>}
    </div>
  )
}

export function PlatformSources({ initialPointId }: { initialPointId?: string }) {
  const points = usePoints('')
  const [selectedId, setSelectedId] = useState(() => {
    if (initialPointId) return initialPointId
    try { return sessionStorage.getItem('reo.sources.selectedPoint') ?? undefined } catch { return undefined }
  })
  const listedPoints = points.data?.pages.flatMap((page) => page.items) ?? []
  const needsLinkedPoint = selectedId !== undefined && !points.isPending &&
    !listedPoints.some((point) => point.id === selectedId)
  const linkedPoint = usePoint(needsLinkedPoint ? selectedId : undefined)
  const items = linkedPoint.data ? [linkedPoint.data, ...listedPoints] : listedPoints
  const defaultPointId = initialPointId || (needsLinkedPoint && !linkedPoint.isError) ? '' : items[0]?.id ?? ''
  const pointId = items.find((point) => point.id === selectedId)?.id ?? defaultPointId
  useEffect(() => {
    if (pointId) {
      try { sessionStorage.setItem('reo.sources.selectedPoint', pointId) } catch { /* Хранилище вкладки недоступно. */ }
    }
  }, [pointId])
  return (
    <section aria-labelledby="platform-title" className="max-w-4xl space-y-4 rounded-sheet border border-line bg-surface p-4 sm:p-6">
      <h2 id="platform-title" className="flex items-center gap-2 text-panel"><MapPin aria-hidden className="size-5" />Источники точки</h2>
      {points.isPending && <output>Загружаем точки…</output>}
      {points.error && <div role="alert">{points.error.message} <button type="button" className={smallButton} onClick={() => void points.refetch()}>Обновить точки</button></div>}
      {linkedPoint.isLoading && selectedId === initialPointId && <output>Загружаем точку по ссылке…</output>}
      {linkedPoint.isError && selectedId === initialPointId && <p role="alert">Не удалось загрузить точку по ссылке.</p>}
      {points.isSuccess && !linkedPoint.isLoading && !items.length && <p>Для подключения площадки добавьте точку в разделе <Link className="underline" to={paths.points}>«Точки»</Link>.</p>}
      {!!items.length && (
        <>
          <label className="block space-y-1 text-small font-semibold">
            <span>Точка</span>
            <select className={fieldClass} value={pointId} onChange={(event) => setSelectedId(event.target.value)}>
              {!pointId && <option value="" disabled>Выберите точку</option>}
              {items.map((point) => <option key={point.id} value={point.id}>{point.name} — {point.address}</option>)}
            </select>
          </label>
          {points.hasNextPage && <button type="button" className={smallButton} disabled={points.isFetchingNextPage}
            onClick={() => void points.fetchNextPage()}>Загрузить ещё точки</button>}
          {pointId && <PointSources key={pointId} pointId={pointId} />}
        </>
      )}
    </section>
  )
}

