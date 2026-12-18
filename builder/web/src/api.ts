import type { Blueprint } from './blueprint'

let csrf = ''

export class ApiError extends Error {
  status: number
  errors: string[]
  constructor(status: number, body: Record<string, unknown>) {
    super(typeof body.detail === 'string' ? body.detail : `Request failed (${status})`)
    this.status = status
    this.errors = Array.isArray(body.errors) ? (body.errors as string[]) : []
  }
}

async function request<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init
  const method = rest.method ?? 'GET'
  const res = await fetch(path, {
    credentials: 'same-origin',
    ...rest,
    method,
    headers: {
      Accept: 'application/json',
      ...(json !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(method !== 'GET' ? { 'X-CSRFToken': csrf } : {}),
    },
    body: json !== undefined ? JSON.stringify(json) : undefined,
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new ApiError(res.status, body)
  }
  return (res.headers.get('content-type')?.includes('json') ? res.json() : res.blob()) as Promise<T>
}

export type Config = { defaults: Blueprint; github_enabled: boolean; csrf_token: string }
export type Endpoint = { method: string; path: string; what: string }
export type Validation = { ok: boolean; errors: string[]; ysws: Record<string, unknown>; endpoints: Endpoint[]; slug: string }
export type GitHubMe = { connected: false } | { connected: true; login: string; avatar_url: string; owners: string[] }
export type Created = { url: string; full_name: string; files: number }

export async function loadConfig(): Promise<Config> {
  const config = await request<Config>('/api/config')
  csrf = config.csrf_token
  return config
}

export const validate = (blueprint: Blueprint) => request<Validation>('/api/validate', { method: 'POST', json: { blueprint } })
export const githubMe = () => request<GitHubMe>('/api/github/me')
export const githubLogout = () => request('/api/github/logout', { method: 'POST' })
export const createRepo = (blueprint: Blueprint, repo: { owner: string; name: string; private: boolean }) =>
  request<Created>('/api/github/create', { method: 'POST', json: { blueprint, repo } })

export async function downloadZip(blueprint: Blueprint, slug: string) {
  const blob = await request<Blob>('/api/download', { method: 'POST', json: { blueprint } })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${slug}-backend.zip`
  a.click()
  URL.revokeObjectURL(url)
}
