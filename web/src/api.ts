import { forgetLocalDraft, type Blueprint, type PlatformAnalysis } from './blueprint'

let csrf = ''

export class ApiError extends Error {
  status: number
  errors: string[]
  body: Record<string, unknown>
  constructor(status: number, body: Record<string, unknown>) {
    super(typeof body.detail === 'string' ? body.detail : `Request failed (${status})`)
    this.status = status
    this.body = body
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
    // Signed out or lost the NDA in the meantime: start from the gate again.
    if ((res.status === 401 && !String(body.code).startsWith('github')) || (res.status === 403 && body.code === 'nda_required')) window.dispatchEvent(new Event('builder:gate'))
    throw new ApiError(res.status, body)
  }
  return (res.headers.get('content-type')?.includes('json') ? res.json() : res.blob()) as Promise<T>
}

export type Account = { id: number; name: string; email: string; slack_id: string; avatar_url: string; is_admin?: boolean }
export type NdaState = { required: boolean; signed: boolean | null; sign_url: string; unavailable?: boolean }
export type Config = {
  account: Account | null
  nda: NdaState
  signin_enabled: boolean
  dev_login: boolean
  defaults: Blueprint
  github_enabled: boolean
  csrf_token: string
}
export type Generation = {
  id: number
  kind: 'github' | 'zip'
  program_name: string
  slug: string
  repo_full_name: string
  repo_url: string
  files: number
  created_at: string
  review_mode: string
  build_id?: string
}
export type Endpoint = { method: string; path: string; what: string }
export type Validation = { ok: boolean; errors: string[]; ysws: Record<string, unknown>; endpoints: Endpoint[]; slug: string }
export type GitHubMe = { connected: false } | { connected: true; login: string; avatar_url: string; owners: string[] }
export type Created = { url: string; full_name: string; files: number }

export async function loadConfig(): Promise<Config> {
  const config = await request<Config>('/api/config')
  csrf = config.csrf_token
  return config
}

export const devLogin = () => request('/api/auth/dev-login', { method: 'POST' })
// Signing out also forgets this browser's copy of the draft: on a shared
// computer, the next person mustn't see it (it's still on the server).
export const logout = () => request('/api/auth/logout', { method: 'POST' }).then((r) => {
  forgetLocalDraft()
  return r
})

export type ServerDraft = { blueprint: Partial<Blueprint>; updated_at: string }
/** Every draft call names the account it is for; the server answers 401
 *  account_changed (and the app reloads) if the browser is now someone else. */
const draftUrl = (account: number) => `/api/draft?account=${account}`
export const getDraft = (account: number) => request<{ draft: ServerDraft | null }>(draftUrl(account)).then((d) => d.draft)
/** Saves on top of the server copy dated `base` (null: there is none). A 409
 *  ApiError carries the newer server copy in `body.draft`, to merge with. */
export const putDraft = (account: number, blueprint: Blueprint, base: string | null, keepalive = false) =>
  request<{ draft: { updated_at: string } }>(draftUrl(account), { method: 'PUT', json: { blueprint, base }, keepalive }).then((d) => d.draft)
export const deleteDraft = (account: number) => request(draftUrl(account), { method: 'DELETE' })
export const listGenerations = () => request<{ generations: Generation[] }>('/api/generations')
export const getGeneration = (id: number) => request<Generation & { blueprint: Blueprint }>(`/api/generations/${id}`)
export const deleteGeneration = (id: number) => request(`/api/generations/${id}`, { method: 'DELETE' })

export const analyzePlatform = (markdown: string, ship_fields: { key: string }[]) =>
  request<{ analysis: PlatformAnalysis; model: string }>('/api/review-platform/analyze', { method: 'POST', json: { markdown, ship_fields } })
export const starterPreview = () => request<{ html: string; css: string; js: string }>('/api/starter-preview')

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

// -- builder admins -------------------------------------------------------------------

export type AdminAccount = Account & {
  hca_sub: string
  verification_status: string
  created_at: string
  last_login_at: string
  is_banned: boolean
  banned_at: string | null
  ban_reason: string
  generations: number | null
}
export type AdminEvent = { action: string; by: string | null; detail: { reason?: string }; at: string }
export type AdminAccountDetail = {
  account: AdminAccount
  generations: Generation[]
  draft: { program_name: string; updated_at: string } | null
  events: AdminEvent[]
}
export const adminAccounts = (q = '') =>
  request<{ accounts: AdminAccount[] }>(`/api/admin/accounts${q ? `?q=${encodeURIComponent(q)}` : ''}`).then((d) => d.accounts)
export const adminAccount = (id: number) => request<AdminAccountDetail>(`/api/admin/accounts/${id}`)
export const adminGeneration = (id: number) =>
  request<Generation & { blueprint: Blueprint; ysws: unknown; account: Account }>(`/api/admin/generations/${id}`)
export const adminBuild = (buildId: string) =>
  request<Generation & { account: Account }>(`/api/admin/builds/${encodeURIComponent(buildId)}`)
export const adminBan = (id: number, banned: boolean, reason = '') =>
  request<{ account: AdminAccount }>(`/api/admin/accounts/${id}/ban`, { method: 'POST', json: { banned, reason } }).then((d) => d.account)
