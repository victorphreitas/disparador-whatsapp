import { getToken } from '@/auth/tokenStore'
import { env } from '@/lib/env'

import type { paths } from './schema'

type HttpMethod = 'get' | 'post' | 'put' | 'patch' | 'delete'
type SuccessStatus = 200 | 201 | 202 | 204

type PathsWith<M extends HttpMethod> = {
  [P in keyof paths]: paths[P] extends Record<M, object> ? P : never
}[keyof paths]

type Operation<P extends keyof paths, M extends HttpMethod> = paths[P] extends Record<M, infer Op>
  ? Op
  : never

// `?` no padrão: o gerador marca `query?` quando nenhum parâmetro é obrigatório.
type ParamsOf<Op, K extends 'query' | 'path' | 'header'> = Op extends {
  parameters: { [P in K]?: infer T }
}
  ? T
  : never

type JsonBodyOf<Op> = Op extends {
  requestBody?: { content: { 'application/json': infer T } }
}
  ? T
  : never

type ResponseOf<Op> = Op extends { responses: infer R }
  ? {
      [S in keyof R & SuccessStatus]: R[S] extends { content: { 'application/json': infer T } }
        ? T
        : undefined
    }[keyof R & SuccessStatus]
  : never

export interface RequestOptions<Op> {
  path?: ParamsOf<Op, 'path'>
  query?: ParamsOf<Op, 'query'>
  header?: ParamsOf<Op, 'header'>
  body?: JsonBodyOf<Op>
  /** Corpo que não é JSON: upload de arquivo ou formulário. */
  form?: FormData | URLSearchParams
  /** false = sem Bearer e sem logout no 401 (usado pelo próprio login). */
  auth?: boolean
  signal?: AbortSignal
}

const FALLBACK_MESSAGES: Record<number, string> = {
  400: 'Requisição inválida.',
  401: 'Não autenticado.',
  403: 'Acesso negado.',
  404: 'Recurso não encontrado.',
  409: 'Conflito com o estado atual do recurso.',
  422: 'Dados inválidos.',
  429: 'Muitas requisições. Tente novamente em instantes.',
  500: 'Erro interno. Tente novamente mais tarde.',
  503: 'Serviço indisponível.',
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: unknown

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

let onUnauthorized: (() => void) | null = null

/** O AuthProvider registra aqui o que fazer quando o token deixa de valer. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler
}

function buildUrl(template: string, path: unknown, query: unknown): string {
  const pathParams = (path ?? {}) as Record<string, string | number>
  const resolved = template.replace(/\{(\w+)\}/g, (_, name: string) =>
    encodeURIComponent(String(pathParams[name])),
  )
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries((query ?? {}) as Record<string, unknown>)) {
    if (value === undefined || value === null) continue
    for (const item of Array.isArray(value) ? value : [value]) search.append(key, String(item))
  }
  const queryString = search.toString()
  return `${env.apiUrl}${resolved}${queryString ? `?${queryString}` : ''}`
}

async function toApiError(response: Response): Promise<ApiError> {
  const fallback = FALLBACK_MESSAGES[response.status] ?? 'Erro na requisição.'
  const payload: unknown = await response.json().catch(() => null)
  const error = (payload as { error?: { code?: string; message?: string; details?: unknown } } | null)
    ?.error
  return new ApiError(
    response.status,
    error?.code ?? 'http_error',
    error?.message ?? fallback,
    error?.details ?? null,
  )
}

async function send<Op>(
  method: HttpMethod,
  template: string,
  options: RequestOptions<Op> = {},
): Promise<Response> {
  const { path, query, header, body, form, auth = true, signal } = options
  const token = auth ? getToken() : null

  const headers = new Headers({ Accept: 'application/json' })
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (body !== undefined) headers.set('Content-Type', 'application/json')
  for (const [name, value] of Object.entries(header ?? {})) headers.set(name, String(value))

  let response: Response
  try {
    response = await fetch(buildUrl(template, path, query), {
      method: method.toUpperCase(),
      headers,
      body: form ?? (body === undefined ? undefined : JSON.stringify(body)),
      signal,
    })
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw cause
    throw new ApiError(0, 'network_error', 'Não foi possível conectar à API.')
  }

  if (!response.ok) {
    // Uma resposta atrasada do token anterior não pode derrubar a sessão que entrou depois.
    if (response.status === 401 && token && token === getToken()) onUnauthorized?.()
    throw await toApiError(response)
  }
  return response
}

async function request<Op>(
  method: HttpMethod,
  template: string,
  options?: RequestOptions<Op>,
): Promise<ResponseOf<Op>> {
  const response = await send(method, template, options)
  if (response.status === 204) return undefined as ResponseOf<Op>
  return (await response.json()) as ResponseOf<Op>
}

export const api = {
  get: <P extends PathsWith<'get'>>(path: P, options?: RequestOptions<Operation<P, 'get'>>) =>
    request<Operation<P, 'get'>>('get', path, options),
  post: <P extends PathsWith<'post'>>(path: P, options?: RequestOptions<Operation<P, 'post'>>) =>
    request<Operation<P, 'post'>>('post', path, options),
  put: <P extends PathsWith<'put'>>(path: P, options?: RequestOptions<Operation<P, 'put'>>) =>
    request<Operation<P, 'put'>>('put', path, options),
  patch: <P extends PathsWith<'patch'>>(path: P, options?: RequestOptions<Operation<P, 'patch'>>) =>
    request<Operation<P, 'patch'>>('patch', path, options),
  delete: <P extends PathsWith<'delete'>>(
    path: P,
    options?: RequestOptions<Operation<P, 'delete'>>,
  ) => request<Operation<P, 'delete'>>('delete', path, options),
  /** GET de arquivo (CSV): mesmo Bearer e mesmos erros, mas a resposta não é JSON. */
  download: async <P extends PathsWith<'get'>>(
    path: P,
    options?: RequestOptions<Operation<P, 'get'>>,
  ): Promise<Blob> => (await send<Operation<P, 'get'>>('get', path, options)).blob(),
}
