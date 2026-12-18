// Thin client for the Django API. Sessions are cookies; writes carry the CSRF
// token the /session endpoint hands out (the CSRF cookie is HttpOnly).

export type Program = {
  name: string
  slug: string
  tagline: string
  currency_name: string
  currency_symbol: string
  track: string
  contact_email: string
  slack_channel: string
}

export type Rules = {
  lang_required: string[]
  lang_min_ratio: number
  lang_capped: string[]
  lang_capped_max_ratio: number
  source_extensions: string[]
  min_source_files: number
  min_ship_hours: number
  currency_per_hour: number
  max_hours_per_project: number | null
  require_verification?: boolean
  hackatime_start_date: string | null
}

export type User = {
  id: number
  display_name: string
  email: string
  slack_id: string
  role: string
  is_eligible: boolean
  verification_status: string
  balance: number
  avatar_url: string
  can_review: boolean
  is_admin: boolean
  hackatime_connected: boolean
}

export type Session = {
  program: Program
  rules: Rules
  shop_open: boolean
  allow_signups: boolean
  user: User | null
  messages: { level: string; text: string }[]
  csrf_token: string
}

export type ProjectState = 'draft' | 'in_review' | 'needs_checkpoint' | 'approved' | 'rejected'

export type Project = {
  id: number
  user: number
  name: string
  description: string
  repo_url: string
  demo_url: string
  hackatime_projects: string[]
  cover_url: string | null
  state: ProjectState
  check_status: 'pass' | 'fail' | 'inconclusive'
  check_reasons: string[]
  language_ratio: number | null
  total_seconds: number | null
  source_files: number | null
  total_files: number | null
  last_checked_at: string | null
  reviewer_notes: string
  created_at: string
  updated_at: string
}

export type CheckOutcome = {
  status: 'pass' | 'fail' | 'inconclusive'
  source: 'github' | 'hackatime' | 'none'
  reasons: string[]
  metrics: Record<string, number>
  github_error?: string
}

export type ShipResult = { state: ProjectState; check: CheckOutcome; review?: unknown }

export type HackatimeProject = { name: string; total_seconds: number }

export type ShopItem = {
  id: number
  name: string
  description: string
  price: number
  hours_equivalent: string
  stock: number
  image: string | null
}

export type OrderState = 'pending' | 'fulfilled' | 'cancelled' | 'refunded'

export type Order = {
  id: number
  user: number
  item: ShopItem
  quantity: number
  unit_price: number
  total_amount: number
  state: OrderState
  refunded_amount: number
  placed_at: string | null
  created_at: string
  fulfilled_at: string | null
}

export type LedgerEntry = {
  id: number
  kind: 'ship' | 'purchase' | 'refund' | 'adjustment'
  amount: number
  seconds: number
  reason: string
  project: number | null
  created_at: string
}

export type Page<T> = { next: string | null; previous: string | null; results: T[] }

export class ApiError extends Error {
  status: number
  code: string
  fields: string[]
  body: Record<string, unknown>

  constructor(status: number, body: Record<string, unknown>) {
    super(ApiError.describe(status, body))
    this.status = status
    this.code = typeof body.code === 'string' ? body.code : ''
    this.fields = Array.isArray(body.fields) ? (body.fields as string[]) : []
    this.body = body
  }

  static describe(status: number, body: Record<string, unknown>): string {
    if (typeof body.detail === 'string') return body.detail
    // DRF validation errors: {field: ["message"]}
    for (const [field, value] of Object.entries(body)) {
      const message = Array.isArray(value) ? value[0] : value
      if (typeof message === 'string') {
        return field === 'non_field_errors' ? message : `${labelFor(field)}: ${message}`
      }
    }
    if (status === 429) return 'Slow down a little and try again in a moment.'
    if (status >= 500) return 'Something went wrong on our side. Please try again.'
    return 'That didn’t work. Please try again.'
  }
}

function labelFor(field: string): string {
  return field.replace(/_url$/, ' URL').replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())
}

let csrfToken = ''
export function setCsrfToken(token: string) {
  csrfToken = token
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init
  const method = (rest.method ?? 'GET').toUpperCase()
  const response = await fetch(path.startsWith('/') ? path : `/api/v1/${path}`, {
    credentials: 'same-origin',
    ...rest,
    method,
    headers: {
      Accept: 'application/json',
      ...(json !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(method !== 'GET' ? { 'X-CSRFToken': csrfToken } : {}),
      ...headers,
    },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  })
  if (response.status === 204) return undefined as T
  const text = await response.text()
  let body: unknown = {}
  try {
    body = text ? JSON.parse(text) : {}
  } catch {
    body = {}
  }
  if (!response.ok) throw new ApiError(response.status, (body ?? {}) as Record<string, unknown>)
  return body as T
}

export const loginUrl = (next = '/app/dashboard') =>
  `/api/v1/auth/login?next=${encodeURIComponent(next)}`

export const hackatimeConnectUrl = (next = '/app/settings') =>
  `/api/v1/hackatime/connect?next=${encodeURIComponent(next)}`
