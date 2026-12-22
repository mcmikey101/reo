// HTTP-клиент API бэкенда. Общие правила API — docs/api-contract.md, раздел 1.

const DEFAULT_API_URL = 'http://localhost:8000'
let sessionRequests = new AbortController()

export function invalidateRequests() {
  sessionRequests.abort(new DOMException('Сессия изменилась', 'AbortError'))
  sessionRequests = new AbortController()
}

const DEFAULT_TIMEOUT_MS = 10_000

/** Адрес API без «/» в конце: VITE_API_URL или http://localhost:8000 */
export const API_URL = (import.meta.env.VITE_API_URL?.trim() || DEFAULT_API_URL).replace(/\/+$/, '')

/**
 * Что пошло не так:
 * - network — API не ответил: сервис не запущен, нет сети, запрет CORS;
 * - timeout — API не уложился во время ожидания;
 * - http — ответ 4xx или 5xx;
 * - parse — ответ не JSON или не того формата.
 */
export type ApiErrorKind = 'network' | 'timeout' | 'http' | 'parse'

interface ApiErrorInit {
  kind: ApiErrorKind
  status?: number
  code?: string
  details?: unknown
  cause?: unknown
}

export class ApiError extends Error {
  readonly kind: ApiErrorKind
  /** HTTP-статус, если kind = 'http' */
  readonly status?: number
  /** Машинный код из тела ошибки: validation_error, not_found и т. д. */
  readonly code?: string
  /** Подробности из тела ошибки, например поля формы */
  readonly details?: unknown

  constructor(message: string, init: ApiErrorInit) {
    super(message, { cause: init.cause })
    this.name = 'ApiError'
    this.kind = init.kind
    this.status = init.status
    this.code = init.code
    this.details = init.details
  }
}

interface RequestOptions {
  /** Сигнал отмены, например от TanStack Query */
  signal?: AbortSignal
  timeoutMs?: number
}

/** GET-запрос к API. Возвращает разобранный JSON или бросает ApiError. */
export function apiGet(path: string, options?: RequestOptions): Promise<unknown> {
  return apiRequest(path, { ...options, method: 'GET' })
}

interface ApiRequestOptions extends RequestOptions {
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE'
  body?: object
}

async function request(path: string, options: ApiRequestOptions, accept: string) {
  const sessionSignal = sessionRequests.signal
  const timeout = AbortSignal.timeout(options.timeoutMs ?? DEFAULT_TIMEOUT_MS)
  const signals = [sessionSignal, timeout]
  if (options.signal) signals.push(options.signal)
  const headers = new Headers({ Accept: accept })
  const { body } = options
  if (body && !(body instanceof FormData)) headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(API_URL + path, {
      credentials: 'include',
      method: options.method,
      headers,
      body: body instanceof FormData ? body : JSON.stringify(body),
      signal: AbortSignal.any(signals),
    })
  } catch (cause) {
    sessionSignal.throwIfAborted()
    if (timeout.aborted) throw new ApiError('API не ответил вовремя', { kind: 'timeout', cause })
    throw new ApiError('API недоступен', { kind: 'network', cause })
  }

  sessionSignal.throwIfAborted()
  if (!response.ok) {
    const error = await toHttpError(response)
    sessionSignal.throwIfAborted()
    if (response.status === 401 && !path.startsWith('/auth/')) {
      window.dispatchEvent(new Event('reo:unauthorized'))
    }
    throw error
  }
  return { response, sessionSignal }
}

export async function apiFile(path: string, options: ApiRequestOptions, type: string) {
  const { response, sessionSignal } = await request(path, options, type + ', application/json')
  if (response.headers.get('Content-Type')?.split(';')[0] !== type) {
    throw new ApiError('Сервер вернул неожиданный формат файла', { kind: 'parse' })
  }
  const blob = await response.blob()
  sessionSignal.throwIfAborted()
  if (!blob.size) throw new ApiError('Сервер вернул пустой файл', { kind: 'parse' })
  return { blob, disposition: response.headers.get('Content-Disposition') }
}

export async function apiRequest(path: string, options: ApiRequestOptions): Promise<unknown> {
  const { response, sessionSignal } = await request(path, options, 'application/json')
  if (response.status === 204) return

  let data: unknown
  try {
    data = await response.json()
  } catch (cause) {
    sessionSignal.throwIfAborted()
    throw new ApiError('API вернул ответ не в формате JSON', { kind: 'parse', cause })
  }
  sessionSignal.throwIfAborted()
  return data
}

/** Тело ошибки API: {"error": {"code", "message", "details"}} — docs/api-contract.md, раздел 1.5 */
interface ErrorBody {
  error: { code: string; message: string; details: unknown }
}

function isErrorBody(body: unknown): body is ErrorBody {
  if (typeof body !== 'object' || body === null || !('error' in body)) return false
  const error = body.error
  return (
    typeof error === 'object' &&
    error !== null &&
    'code' in error &&
    typeof error.code === 'string' &&
    'message' in error &&
    typeof error.message === 'string'
  )
}

async function toHttpError(response: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    // Тело не JSON — сообщим только статус
  }
  if (isErrorBody(body)) {
    return new ApiError(body.error.message, {
      kind: 'http',
      status: response.status,
      code: body.error.code,
      details: body.error.details,
    })
  }
  return new ApiError(`API ответил ошибкой ${response.status}`, { kind: 'http', status: response.status })
}
