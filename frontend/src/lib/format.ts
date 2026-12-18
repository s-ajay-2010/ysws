import type { OrderState, ProjectState } from './api'

export function hours(seconds: number | null | undefined): string {
  const h = (seconds ?? 0) / 3600
  if (h === 0) return '0 h'
  if (h < 0.1) return '< 0.1 h'
  return `${h.toFixed(h < 10 ? 1 : 0)} h`
}

export function date(iso: string | null | undefined): string {
  if (!iso) return ''
  return new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

export function percent(ratio: number): string {
  return `${Math.round(ratio * 100)}%`
}

export const projectStates: Record<ProjectState, { label: string; tone: Tone; hint: string }> = {
  draft: { label: 'Draft', tone: 'stone', hint: 'Not shipped yet.' },
  in_review: { label: 'In review', tone: 'blue', hint: 'A reviewer is looking at it.' },
  needs_checkpoint: {
    label: 'Needs changes',
    tone: 'amber',
    hint: 'It didn’t meet the rules yet. Fix the issues and ship again.',
  },
  approved: { label: 'Approved', tone: 'green', hint: 'Approved and paid out. Nice work!' },
  rejected: { label: 'Rejected', tone: 'red', hint: 'Read the reviewer’s notes, improve it and ship again.' },
}

export const orderStates: Record<OrderState, { label: string; tone: Tone }> = {
  pending: { label: 'On its way', tone: 'blue' },
  fulfilled: { label: 'Fulfilled', tone: 'green' },
  cancelled: { label: 'Cancelled', tone: 'stone' },
  refunded: { label: 'Refunded', tone: 'amber' },
}

export type Tone = 'stone' | 'blue' | 'amber' | 'green' | 'red' | 'orange'
