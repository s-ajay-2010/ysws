// The builder's form state: one "blueprint" posted to the builder API.
// Mirrors server/forge/blueprint.py (DEFAULT_BLUEPRINT).

export type Stage = 'fraud' | 'first_pass' | 'second_pass'
export type CustomStage = { key: string; label: string; kind: 'check' | 'review'; admins_only: boolean }
export type StageEntry = Stage | CustomStage

export type FieldType = 'text' | 'long_text' | 'url' | 'number' | 'checkbox' | 'select'
export type ShipField = { key: string; label: string; type: FieldType; required: boolean; help: string; options: string[] }

export type PayoutBlock =
  | { type: 'quality' | 'first_ship' | 'streak' | 'events' }
  | { type: 'bonus'; amount: number; label: string; when: 'always' | 'first_ship' }
  | { type: 'cap'; max: number; label: string }

export type Endpoint = { method: string; url: string; purpose: string }
export type PlatformAnalysis = {
  platform_name: string
  summary: string
  auth: string
  submit: Endpoint | null
  submit_fields: { platform_field: string; source: string; required: boolean; notes: string }[]
  decision_mechanism: 'webhook' | 'polling' | 'both' | 'unclear'
  webhook_events: string[]
  webhook_verification: string
  polling: Endpoint | null
  status_mapping: { platform_status: string; our_status: string }[]
  hours_field: string
  other_endpoints: Endpoint[]
  env_vars: { name: string; purpose: string }[]
  next_steps: string[]
  warnings: string[]
}

export type Frontend = {
  enabled: boolean
  accent: string
  logo: string
  theme: 'auto' | 'light' | 'dark'
  hero_title: string
  hero_text: string
  sections: { shop: boolean; wallet: boolean; rules: boolean }
}

export type PayoutEvent = {
  name: string
  starts_at: string
  ends_at: string
  ship_multiplier: number
  reviewer_multiplier: number
}

export type Blueprint = {
  program: { name: string; slug: string; tagline: string; track: string; contact_email: string; slack_channel: string }
  currency: { name: string; symbol: string; per_hour: number; max_hours: number | null }
  rules: {
    lang_required: string[]
    lang_min_ratio: number
    lang_capped: string[]
    lang_capped_max_ratio: number
    source_extensions: string[]
    min_source_files: number
    min_ship_hours: number
    hackatime_start_date: string | null
  }
  signin: { allow_signups: boolean; require_verification: boolean }
  reviews: { mode: 'own' | 'ari' | 'other'; platform: PlatformAnalysis | null; stages: StageEntry[]; claim_minutes: number; draft_minutes: number; require_nda: boolean; nda_api_base: string; reviewers: string[] }
  reviewer_pay: { enabled: boolean; per_review: number }
  multipliers: {
    quality: { enabled: boolean; min: number; max: number; default: number }
    first_ship: { enabled: boolean; multiplier: number }
    streak: { enabled: boolean; step: number; max: number }
    events: boolean
  }
  events: PayoutEvent[]
  fraud: {
    max_hours_per_day: number
    max_hours_per_source_file: number
    flag_untrusted_hackatime: boolean
    flag_shared_repos: boolean
  }
  modules: { shop: boolean; slack: boolean; airtable: boolean }
  ship_fields: ShipField[]
  payouts: { blocks: PayoutBlock[] }
  frontend: Frontend
}

export const stageKey = (s: StageEntry) => (typeof s === 'string' ? s : s.key)
export const stageLabel = (s: StageEntry) => (typeof s === 'string' ? STAGE_LABELS[s] : s.label || s.key)
export const keyFrom = (label: string) =>
  label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').replace(/^(\d)/, 'f_$1').slice(0, 31) || 'field'

export const STAGE_LABELS: Record<Stage, string> = {
  fraud: 'Fraud check',
  first_pass: '1st pass',
  second_pass: '2nd pass',
}

export function slugify(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 63) || 'ysws'
}

const STORAGE_KEY = 'ysws-builder-blueprint'
const META_KEY = 'ysws-builder-draft-meta'
const BASE_KEY = 'ysws-builder-draft-base'

// localStorage as JSON; private mode or a full quota just means no local copy.
function readJson<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : null
  } catch {
    return null
  }
}

function writeJson(key: string, value: unknown) {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, JSON.stringify(value))
  } catch {
    /* no local copy */
  }
}

/** Whose draft this browser holds, when it was last edited here (ms), and the
 *  server copy it last saw or saved: its time (ms; 0 = never) and its exact
 *  `updated_at` (what a save says it builds on). */
export type DraftMeta = { owner: string; editedAt: number; syncedAt: number; syncedIso: string | null }

/** The server copy this browser last synced: the common ancestor for a merge. */
export const draftBase = () => readJson<Partial<Blueprint>>(BASE_KEY)
export const setDraftBase = (base: Partial<Blueprint> | null) => writeJson(BASE_KEY, base)
export const draftMeta = () => readJson<DraftMeta>(META_KEY)
export const setDraftMeta = (meta: DraftMeta) => writeJson(META_KEY, meta)
export const saveDraft = (bp: Blueprint) => writeJson(STORAGE_KEY, bp)

/** A saved (possibly older, partial) blueprint laid over today's defaults. */
export function withDefaults(saved: Partial<Blueprint>, defaults: Blueprint): Blueprint {
  const out = structuredClone(defaults) as Record<string, unknown>
  for (const [key, value] of Object.entries(saved)) {
    if (!(key in out)) continue
    const base = out[key]
    out[key] = base && typeof base === 'object' && !Array.isArray(base) && value && typeof value === 'object' && !Array.isArray(value)
      ? { ...base, ...value }
      : value
  }
  // The starter site's old default accent becomes today's (Hack Club Red);
  // a colour someone picked stays as it is. (Mirrors merged() on the server.)
  const frontend = out.frontend as { accent?: string } | undefined
  if (frontend?.accent?.toLowerCase() === '#ea580c') frontend.accent = '#ec3750'
  return out as Blueprint
}

export function loadDraft(defaults: Blueprint): Blueprint | null {
  const saved = readJson<Partial<Blueprint>>(STORAGE_KEY)
  return saved ? withDefaults(saved, defaults) : null
}

export function forgetLocalDraft() {
  for (const key of [STORAGE_KEY, META_KEY, BASE_KEY]) writeJson(key, null)
}

/** How many stages of the pipeline are reviews (each needs its own person). */
export function reviewStageCount(stages: StageEntry[]): number {
  return stages.filter((st) => (typeof st === 'string' ? st !== 'fraud' : st.kind === 'review')).length
}

/** Languages a backend can be generated in. Only ready ones can be picked. */
export const BACKENDS = [
  { key: 'django', name: 'Python', framework: 'Django', ready: true, text: 'The full backend: everything in the steps, tested, with an admin panel.' },
  { key: 'typescript', name: 'TypeScript', framework: 'Node', ready: false, text: 'Being built now: the same API for teams who live in JavaScript.' },
  { key: 'rails', name: 'Ruby', framework: 'Rails', ready: false, text: 'Being built now: the same API on Rails.' },
] as const
export type BackendKey = (typeof BACKENDS)[number]['key']
