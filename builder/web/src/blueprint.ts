// The builder's form state: one "blueprint" posted to the builder API.
// Mirrors builder/server/forge/blueprint.py (DEFAULT_BLUEPRINT).

export type Stage = 'fraud' | 'first_pass' | 'second_pass'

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
  reviews: { mode: 'own' | 'ari'; stages: Stage[]; claim_minutes: number; draft_minutes: number; require_nda: boolean; nda_api_base: string }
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
}

export const STAGE_LABELS: Record<Stage, string> = {
  fraud: 'Fraud check',
  first_pass: '1st pass',
  second_pass: '2nd pass',
}

export function slugify(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 63) || 'ysws'
}

const STORAGE_KEY = 'ysws-builder-blueprint'

export function saveDraft(bp: Blueprint) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(bp))
  } catch {
    /* private mode: fine */
  }
}

export function loadDraft(defaults: Blueprint): Blueprint {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return defaults
    const saved = JSON.parse(raw) as Partial<Blueprint>
    const out = structuredClone(defaults) as Record<string, unknown>
    for (const [key, value] of Object.entries(saved)) {
      if (!(key in out)) continue
      const base = out[key]
      out[key] = base && typeof base === 'object' && !Array.isArray(base) && value && typeof value === 'object' && !Array.isArray(value)
        ? { ...base, ...value }
        : value
    }
    return out as Blueprint
  } catch {
    return defaults
  }
}

export function clearDraft() {
  localStorage.removeItem(STORAGE_KEY)
}
