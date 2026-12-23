import {
  CalendarClock,
  ClipboardList,
  LayoutTemplate,
  Gavel,
  Lock,
  MessageSquare,
  Plus,
  ShieldAlert,
  ShoppingBag,
  Sparkles,
  Table2,
  Trash2,
  UserCheck,
  Wallet,
} from 'lucide-react'
import { STAGE_LABELS, keyFrom, reviewStageCount, slugify, stageKey, type Blueprint, type FieldType, type Frontend, type PayoutBlock, type ShipField, type StageEntry } from './blueprint'
import { useState } from 'react'
import { Palette, SortableList } from './dnd'
import { PlatformPanel } from './platform'
import { SitePreview } from './preview'
import { Card, DurationInput, FeatureCard, Field, NumberInput, StepHeader, Tags, Text, Toggle, inputClass } from './ui'

export type Update = (fn: (draft: Blueprint) => void) => void
type Props = { bp: Blueprint; update: Update }

export function ProgramStep({ bp, update }: Props) {
  const p = bp.program
  return (
    <>
      <StepHeader step={1} title="Your program">
        The basics. Everything here can be changed later in the generated backend.
      </StepHeader>
      <Card className="grid gap-5 @xl:grid-cols-2">
        <Field label="Program name">
          <Text value={p.name} placeholder="Pixel Forge" onChange={(v) => update((d) => void (d.program.name = v))} />
        </Field>
        <Field label="Short id" hint={`Used in URLs and sent to Ari. Leave empty for “${slugify(p.name)}”.`}>
          <Text value={p.slug} placeholder={slugify(p.name)} onChange={(v) => update((d) => void (d.program.slug = v))} />
        </Field>
        <div className="@xl:col-span-2">
          <Field label="Tagline">
            <Text value={p.tagline} onChange={(v) => update((d) => void (d.program.tagline = v))} />
          </Field>
        </div>
        <Field label="Project track" hint="software, hardware, game, …">
          <Text value={p.track} onChange={(v) => update((d) => void (d.program.track = v))} />
        </Field>
        <Field label="Slack channel">
          <Text value={p.slack_channel} placeholder="#pixel-forge" onChange={(v) => update((d) => void (d.program.slack_channel = v))} />
        </Field>
        <Field label="Contact email">
          <Text value={p.contact_email} placeholder="team@pixel-forge.dev" onChange={(v) => update((d) => void (d.program.contact_email = v))} />
        </Field>
      </Card>
    </>
  )
}

const BLOCK_INFO: Record<string, { label: string; hint: string }> = {
  quality: { label: 'Quality score', hint: 'Reviewers rate each ship; the score multiplies it.' },
  first_ship: { label: 'First-ship bonus', hint: 'Multiplies a participant’s first approved project.' },
  streak: { label: 'Streak bonus', hint: 'More for each approved ship in a row; a rejection resets it.' },
  events: { label: 'Events', hint: 'Multipliers from limited-time events running at approval.' },
  bonus: { label: 'Flat bonus', hint: 'Adds a fixed amount, on every ship or only a first one.' },
  cap: { label: 'Payout cap', hint: 'No single ship pays more than this.' },
}

function newBlock(type: string): PayoutBlock {
  if (type === 'bonus') return { type: 'bonus', amount: 10, label: 'Bonus', when: 'always' }
  if (type === 'cap') return { type: 'cap', max: 500, label: 'Payout cap' }
  return { type } as PayoutBlock
}

/** What a ship earns: the same steps, in the same order, as the backend. */
function simulate(bp: Blueprint, s: { hours: number; quality: number; first: boolean; streak: number; event: number }) {
  const m = bp.multipliers
  const hours = bp.currency.max_hours ? Math.min(s.hours, bp.currency.max_hours) : s.hours
  let amount = hours * bp.currency.per_hour
  const steps: string[] = [`${hours} h × ${bp.currency.per_hour} = ${round(amount)}`]
  for (const b of bp.payouts.blocks) {
    if (b.type === 'quality') { amount *= s.quality; steps.push(`× ${s.quality} quality`) }
    else if (b.type === 'first_ship' && s.first) { amount *= m.first_ship.multiplier; steps.push(`× ${m.first_ship.multiplier} first ship`) }
    else if (b.type === 'streak' && s.streak > 0) { const f = Math.min(1 + m.streak.step * s.streak, m.streak.max); amount *= f; steps.push(`× ${round(f, 2)} streak`) }
    else if (b.type === 'events' && s.event !== 1) { amount *= s.event; steps.push(`× ${s.event} event`) }
    else if (b.type === 'bonus' && (b.when === 'always' || s.first)) { amount += b.amount; steps.push(`+ ${b.amount} ${b.label}`) }
    else if (b.type === 'cap' && amount > b.max) { amount = b.max; steps.push(`capped at ${b.max}`) }
  }
  return { amount: Math.round(amount), steps }
}
const round = (n: number, d = 1) => Math.round(n * 10 ** d) / 10 ** d

function PayoutBlocks({ bp, update }: Props) {
  const m = bp.multipliers
  const blocks = bp.payouts.blocks
  const has = (t: string) => blocks.some((b) => b.type === t)
  const [sim, setSim] = useState({ hours: 10, quality: 1.5, first: true, streak: 0, event: 1 })
  const result = simulate(bp, sim)
  const sym = bp.currency.symbol
  const settings = (b: PayoutBlock, i: number) => {
    const set = (patch: Partial<PayoutBlock>) => update((d) => void Object.assign(d.payouts.blocks[i], patch))
    if (b.type === 'quality')
      return (
        <div className="grid grid-cols-3 gap-2">
          <label className="grid gap-1 text-xs text-stone-500">min<NumberInput value={m.quality.min} step={0.05} min={0} onChange={(v) => update((d) => void (d.multipliers.quality.min = v ?? 0))} /></label>
          <label className="grid gap-1 text-xs text-stone-500">max<NumberInput value={m.quality.max} step={0.05} min={0} onChange={(v) => update((d) => void (d.multipliers.quality.max = v ?? 1))} /></label>
          <label className="grid gap-1 text-xs text-stone-500">default<NumberInput value={m.quality.default} step={0.05} min={0} onChange={(v) => update((d) => void (d.multipliers.quality.default = v ?? 1))} /></label>
        </div>
      )
    if (b.type === 'first_ship')
      return <label className="grid gap-1 text-xs text-stone-500">multiplier<NumberInput value={m.first_ship.multiplier} step={0.1} min={0} onChange={(v) => update((d) => void (d.multipliers.first_ship.multiplier = v ?? 1))} /></label>
    if (b.type === 'streak')
      return (
        <div className="grid grid-cols-2 gap-2">
          <label className="grid gap-1 text-xs text-stone-500">added per ship<NumberInput value={m.streak.step} step={0.05} min={0} onChange={(v) => update((d) => void (d.multipliers.streak.step = v ?? 0))} /></label>
          <label className="grid gap-1 text-xs text-stone-500">up to ×<NumberInput value={m.streak.max} step={0.1} min={1} onChange={(v) => update((d) => void (d.multipliers.streak.max = v ?? 1))} /></label>
        </div>
      )
    if (b.type === 'events') return <p className="text-sm text-stone-500">Set up events in the next step.</p>
    if (b.type === 'bonus')
      return (
        <div className="grid grid-cols-2 gap-2">
          <input className={`${inputClass} col-span-2 py-1.5`} value={b.label} aria-label="Bonus name" onChange={(e) => set({ label: e.target.value })} />
          <NumberInput value={b.amount} min={1} onChange={(v) => set({ amount: v ?? 1 })} suffix={sym} />
          <select className={`${inputClass} py-1.5`} value={b.when} aria-label="When" onChange={(e) => set({ when: e.target.value as 'always' | 'first_ship' })}>
            <option value="always">every ship</option>
            <option value="first_ship">first ship only</option>
          </select>
        </div>
      )
    if (b.type === 'cap') return <NumberInput value={b.max} min={1} onChange={(v) => set({ max: v ?? 1 })} suffix={sym} />
    return null
  }
  return (
    <Card className="@container">
      <h3 className="font-semibold">How a ship is paid</h3>
      <p className="text-sm text-stone-500">
        Approved hours × your rate, then each block below in order. Order matters: a bonus before a multiplier gets
        multiplied too; a cap at the end limits everything above it.
      </p>
      <div className="mt-4">
        <Palette
          items={Object.entries(BLOCK_INFO).map(([id, info]) => ({
            id,
            label: info.label,
            hint: info.hint,
            disabled: !['bonus', 'cap'].includes(id) && has(id),
          }))}
          onAdd={(id) => update((d) => void d.payouts.blocks.push(newBlock(id)))}
        />
      </div>
      <div className="mt-3 grid gap-6 @3xl:grid-cols-[1fr_16rem]">
        <SortableList
          items={blocks}
          keyOf={(b, i) => `${b.type}-${i}`}
          onChange={(next) => update((d) => void (d.payouts.blocks = next))}
          onDropNew={(id, index) => update((d) => void d.payouts.blocks.splice(index, 0, newBlock(id)))}
          empty="No blocks: ships pay approved hours × your rate."
          render={(b, i) => (
            <div className="grid gap-2 @lg:grid-cols-[10rem_1fr] @lg:items-center">
              <div>
                <p className="font-medium">{BLOCK_INFO[b.type].label}</p>
                <p className="text-xs text-stone-500">{BLOCK_INFO[b.type].hint}</p>
              </div>
              {settings(b, i)}
            </div>
          )}
        />
        <div className="h-fit rounded-2xl bg-stone-50 p-4 ring-1 ring-stone-200">
          <p className="text-xs font-semibold tracking-wider text-stone-500 uppercase">Try it</p>
          <div className="mt-3 grid grid-cols-2 gap-2 text-sm">
            <label>Hours<NumberInput value={sim.hours} min={0} onChange={(v) => setSim({ ...sim, hours: v ?? 0 })} /></label>
            {has('quality') && <label>Quality<NumberInput value={sim.quality} step={0.05} min={0} onChange={(v) => setSim({ ...sim, quality: v ?? 1 })} /></label>}
            {has('streak') && <label>Streak<NumberInput value={sim.streak} min={0} onChange={(v) => setSim({ ...sim, streak: v ?? 0 })} /></label>}
            {has('events') && <label>Event ×<NumberInput value={sim.event} step={0.1} min={0} onChange={(v) => setSim({ ...sim, event: v ?? 1 })} /></label>}
          </div>
          <label className="mt-2 flex items-center gap-2 text-sm">
            <Toggle checked={sim.first} label="First ship" onChange={(v) => setSim({ ...sim, first: v })} /> First ship
          </label>
          <p className="mt-3 text-3xl font-bold tabular-nums">{result.amount.toLocaleString()} <span className="text-base font-medium text-stone-500">{sym}</span></p>
          <ul className="mt-1 space-y-0.5 text-xs text-stone-500">
            {result.steps.map((step, i) => <li key={i}>{step}</li>)}
          </ul>
        </div>
      </div>
    </Card>
  )
}

export function PayoutsStep({ bp, update }: Props) {
  const c = bp.currency
  return (
    <>
      <StepHeader step={2} title="Currency & payouts">
        What participants earn per approved hour, and the multipliers that boost it. Multipliers stack: a 1.5× first
        ship during a 2× event pays 3×.
      </StepHeader>
      <Card className="mb-6 grid grid-cols-2 gap-5 @2xl:grid-cols-4">
        <Field label="Currency name">
          <Text value={c.name} onChange={(v) => update((d) => void (d.currency.name = v))} />
        </Field>
        <Field label="Symbol">
          <Text value={c.symbol} onChange={(v) => update((d) => void (d.currency.symbol = v))} />
        </Field>
        <Field label="Per approved hour">
          <NumberInput value={c.per_hour} min={1} onChange={(v) => update((d) => void (d.currency.per_hour = v ?? 1))} suffix={c.symbol} />
        </Field>
        <Field label="Hour cap per project" hint="Empty: no cap">
          <NumberInput value={c.max_hours} min={1} allowEmpty onChange={(v) => update((d) => void (d.currency.max_hours = v))} suffix="h" />
        </Field>
      </Card>
      <div className="grid gap-4">
        <PayoutBlocks bp={bp} update={update} />
        <FeatureCard
          icon={<Wallet className="size-5" />}
          title="Pay reviewers"
          text="Reviewers earn currency for every review they complete."
          on={bp.reviewer_pay.enabled}
          onToggle={(v) => update((d) => void (d.reviewer_pay.enabled = v))}
        >
          <Field label="Per review">
            <NumberInput value={bp.reviewer_pay.per_review} min={0} onChange={(v) => update((d) => void (d.reviewer_pay.per_review = v ?? 0))} suffix={c.symbol} />
          </Field>
        </FeatureCard>
      </div>
    </>
  )
}

function isoLocal(value: string): string {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function EventsStep({ bp, update }: Props) {
  const on = bp.payouts.blocks.some((b) => b.type === 'events')
  const addEvent = () =>
    update((d) => {
      const start = new Date()
      start.setDate(start.getDate() + 7)
      start.setHours(0, 0, 0, 0)
      const end = new Date(start)
      end.setDate(end.getDate() + 3)
      d.events.push({
        name: 'Double-hours weekend',
        starts_at: start.toISOString(),
        ends_at: end.toISOString(),
        ship_multiplier: 2,
        reviewer_multiplier: 1,
      })
    })
  return (
    <>
      <StepHeader step={3} title="Limited-time events">
        Boost payouts for a while: a launch week, a holiday sprint, a review blitz. Each event has its own multiplier for
        shipped hours and for reviewer pay. Admins can add more later through the API.
      </StepHeader>
      <FeatureCard
        icon={<CalendarClock className="size-5" />}
        title="Payout events"
        text="Turn on to let events multiply payouts while they run."
        on={on}
        onToggle={(v) =>
          update((d) => {
            d.multipliers.events = v
            d.payouts.blocks = d.payouts.blocks.filter((b) => b.type !== 'events')
            if (v) d.payouts.blocks.push({ type: 'events' })
          })
        }
      />
      {on && (
        <div className="mt-4 space-y-3">
          {bp.events.map((event, i) => (
            <Card key={i} className="relative p-5">
              <button
                type="button"
                className="absolute top-3 right-3 rounded-full p-2 text-stone-400 hover:bg-red-50 hover:text-red-600"
                aria-label={`Remove ${event.name}`}
                onClick={() => update((d) => void d.events.splice(i, 1))}
              >
                <Trash2 className="size-4" />
              </button>
              <div className="grid grid-cols-2 gap-4 @4xl:grid-cols-[1.4fr_1.2fr_1.2fr_0.8fr_0.8fr] @4xl:items-end">
                <div className="col-span-2 pr-10 @4xl:col-span-1 @4xl:pr-0">
                  <Field label="Name">
                    <Text value={event.name} onChange={(v) => update((d) => void (d.events[i].name = v))} />
                  </Field>
                </div>
                <Field label="Starts">
                  <input
                    type="datetime-local"
                    className={`${inputClass} min-w-0`}
                    value={isoLocal(event.starts_at)}
                    onChange={(e) => e.target.value && update((d) => void (d.events[i].starts_at = new Date(e.target.value).toISOString()))}
                  />
                </Field>
                <Field label="Ends">
                  <input
                    type="datetime-local"
                    className={`${inputClass} min-w-0`}
                    value={isoLocal(event.ends_at)}
                    onChange={(e) => e.target.value && update((d) => void (d.events[i].ends_at = new Date(e.target.value).toISOString()))}
                  />
                </Field>
                <Field label="Ship hours ×">
                  <NumberInput value={event.ship_multiplier} step={0.1} min={0} onChange={(v) => update((d) => void (d.events[i].ship_multiplier = v ?? 1))} suffix="×" />
                </Field>
                <Field label="Reviewer pay ×">
                  <NumberInput value={event.reviewer_multiplier} step={0.1} min={0} onChange={(v) => update((d) => void (d.events[i].reviewer_multiplier = v ?? 1))} suffix="×" />
                </Field>
              </div>
            </Card>
          ))}
          <button
            type="button"
            onClick={addEvent}
            className="flex w-full items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-stone-200 py-4 text-sm font-medium text-stone-500 hover:border-accent-300 hover:text-accent-700"
          >
            <Plus className="size-4" /> Add an event
          </button>
        </div>
      )}
    </>
  )
}

function newStage(id: string, existing: StageEntry[]): StageEntry {
  if (id === 'fraud') return 'fraud'
  const kind = id === 'custom_check' ? 'check' : 'review'
  const taken = new Set(existing.map(stageKey))
  let n = 1
  while (taken.has(`${kind}_${n}`)) n++
  return { key: `${kind}_${n}`, label: kind === 'check' ? 'Demo call' : 'Final review', kind, admins_only: false }
}

function StageRow({ stage, index, onChange }: { stage: StageEntry; index: number; onChange: (s: StageEntry) => void }) {
  const badge = (kind: string) => (
    <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${kind === 'check' ? 'bg-red-50 text-red-700' : 'bg-sky-100 text-sky-800'}`}>{kind}</span>
  )
  if (typeof stage === 'string') {
    return (
      <div className="flex items-center gap-3 py-1">
        <span className="grid size-7 place-items-center rounded-full bg-stone-100 text-sm font-bold">{index + 1}</span>
        <span className="font-medium">{STAGE_LABELS[stage]}</span>
        {badge(stage === 'fraud' ? 'check' : 'review')}
        {stage !== 'fraud' && <span className="text-xs text-stone-400">required</span>}
      </div>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-3">
      <span className="grid size-7 place-items-center rounded-full bg-stone-100 text-sm font-bold">{index + 1}</span>
      <input
        className={`${inputClass} w-48 py-1.5`}
        value={stage.label}
        aria-label="Stage name"
        onChange={(e) => onChange({ ...stage, label: e.target.value })}
      />
      <select
        className={`${inputClass.replace('w-full', 'w-28')} py-1.5`}
        value={stage.kind}
        aria-label="Stage kind"
        onChange={(e) => onChange({ ...stage, kind: e.target.value as 'check' | 'review' })}
      >
        <option value="check">check</option>
        <option value="review">review</option>
      </select>
      <label className="flex items-center gap-2 text-sm">
        <Toggle checked={stage.admins_only} label="Admins only" onChange={(v) => onChange({ ...stage, admins_only: v })} />
        Admins only
      </label>
    </div>
  )
}

export function ReviewsStep({ bp, update }: Props) {
  const own = bp.reviews.mode !== 'ari'
  const stages = bp.reviews.stages
  const hasFraud = stages.some((st) => stageKey(st) === 'fraud')
  const f = bp.fraud
  return (
    <>
      <StepHeader step={4} title="Reviews">
        Who decides whether a ship gets paid. Use Hack Club’s Ari, or run your own reviews with a built-in reviewer panel
        and API.
      </StepHeader>
      <div className="@container mb-6"><div className="grid gap-3 @2xl:grid-cols-3">
        {(
          [
            ['own', 'Our own reviewers', 'Two-reviewer approval, fraud checks, a reviewer panel and API in your backend.'],
            ['ari', 'Hack Club’s Ari', 'Ships go to Ari; its decisions come back by webhook.'],
            ['other', 'Another platform', 'Paste its API docs; we work out the endpoints and how to wire it in.'],
          ] as const
        ).map(([mode, title, text]) => (
          <button
            key={mode}
            type="button"
            onClick={() => update((d) => void (d.reviews.mode = mode))}
            className={`rounded-2xl p-5 text-left ring-1 transition ${bp.reviews.mode === mode ? 'bg-stone-900 text-stone-50 ring-stone-900' : 'bg-surface ring-stone-200 hover:ring-accent-300'}`}
          >
            <p className="font-semibold">{title}</p>
            <p className={`mt-1 text-sm ${bp.reviews.mode === mode ? 'text-stone-300' : 'text-stone-500'}`}>{text}</p>
          </button>
        ))}
      </div></div>

      {bp.reviews.mode === 'other' && <PlatformPanel bp={bp} update={update} />}
      {own && (
        <>
          <Card className="mb-6">
            <h3 className="font-semibold">Review pipeline</h3>
            <p className="text-sm text-stone-500">
              Drag stages into the order every ship goes through. A <b>check</b> clears or rejects; a <b>review</b> approves
              with hours and a quality score, asks for changes or rejects. Every review stage needs a different
              reviewer, so a round with three reviews needs three people.
            </p>
            <div className="mt-4">
              <Palette
                items={[
                  { id: 'fraud', label: 'Fraud check', hint: 'Look for faked hours before anyone reviews.', disabled: hasFraud },
                  { id: 'custom_check', label: 'Custom check', hint: 'A yes/no gate, e.g. a demo call or an admin sign-off.' },
                  { id: 'custom_review', label: 'Custom review', hint: 'Another full review, e.g. a final look by a lead.' },
                ]}
                onAdd={(id) => update((d) => void d.reviews.stages.push(newStage(id, d.reviews.stages)))}
              />
            </div>
            <div className="mt-3">
              <SortableList
                items={stages}
                keyOf={(st) => stageKey(st)}
                removable={(st) => !['first_pass', 'second_pass'].includes(stageKey(st))}
                onChange={(next) => update((d) => void (d.reviews.stages = next))}
                onDropNew={(id, index) => update((d) => void d.reviews.stages.splice(index, 0, newStage(id, d.reviews.stages)))}
                render={(st, i) => <StageRow stage={st} index={i} onChange={(next) => update((d) => void (d.reviews.stages[i] = next))} />}
              />
            </div>
            <div className="mt-5 grid gap-4 @xl:grid-cols-2">
              <Field label="A claim lasts at most" hint="Closing the review tab hands it back at once; this caps it otherwise (at least 5 minutes).">
                <DurationInput minutes={bp.reviews.claim_minutes} min={5} onChange={(v) => update((d) => void (d.reviews.claim_minutes = v))} />
              </Field>
              <Field label="Keep unsaved reviews for" hint="Saved on the server, so they follow the reviewer to another device and survive an accidental close. 0 turns it off.">
                <DurationInput minutes={bp.reviews.draft_minutes} onChange={(v) => update((d) => void (d.reviews.draft_minutes = v))} />
              </Field>
            </div>
          </Card>

          <ReviewTeam bp={bp} update={update} />

          <Card className="mb-6">
            <div className="flex items-start gap-4">
              <div className="min-w-0 flex-1">
                <h3 className="font-semibold">Reviewers must have signed the Hack Club NDA</h3>
                <p className="text-sm text-stone-500">
                  Checked with the Hack Club NDA service before a reviewer can see the queue or claim a ship. If the
                  service is down, reviewing pauses rather than letting anyone in.
                </p>
              </div>
              <Toggle checked={bp.reviews.require_nda} label="Reviewer NDA" onChange={(v) => update((d) => void (d.reviews.require_nda = v))} />
            </div>
            {bp.reviews.require_nda && (
              <div className="mt-4">
                <Field label="NDA service URL" hint="Its /api/v1/nda_status endpoint is used. Empty: this builder’s default.">
                  <Text value={bp.reviews.nda_api_base} placeholder="https://…" onChange={(v) => update((d) => void (d.reviews.nda_api_base = v))} />
                </Field>
              </div>
            )}
          </Card>

          {hasFraud && (
            <Card>
              <div className="mb-4 flex items-center gap-3">
                <ShieldAlert className="size-5 text-red-600" />
                <h3 className="font-semibold">Fraud flags</h3>
              </div>
              <p className="mb-4 text-sm text-stone-500">Raised automatically when a project ships and shown to every reviewer. They never decide on their own.</p>
              <div className="grid gap-4 @xl:grid-cols-2">
                <Field label="Flag more than this per day of the project">
                  <NumberInput value={f.max_hours_per_day} min={1} max={24} onChange={(v) => update((d) => void (d.fraud.max_hours_per_day = v ?? 14))} suffix="h" />
                </Field>
                <Field label="Flag more hours than this per source file">
                  <NumberInput value={f.max_hours_per_source_file} min={0.1} step={0.5} onChange={(v) => update((d) => void (d.fraud.max_hours_per_source_file = v ?? 10))} suffix="h" />
                </Field>
                <label className="flex items-center gap-3 text-sm">
                  <Toggle checked={f.flag_untrusted_hackatime} label="Untrusted Hackatime" onChange={(v) => update((d) => void (d.fraud.flag_untrusted_hackatime = v))} />
                  Flag accounts Hackatime doesn’t trust (red / yellow)
                </label>
                <label className="flex items-center gap-3 text-sm">
                  <Toggle checked={f.flag_shared_repos} label="Shared repositories" onChange={(v) => update((d) => void (d.fraud.flag_shared_repos = v))} />
                  Flag a repository another participant already shipped
                </label>
              </div>
            </Card>
          )}
        </>
      )}
    </>
  )
}

export function RulesStep({ bp, update }: Props) {
  const r = bp.rules
  return (
    <>
      <StepHeader step={5} title="Ship rules">
        What a project must be before it can ship. Checked automatically from Hackatime and the GitHub repo.
      </StepHeader>
      <Card className="grid gap-5 @xl:grid-cols-2">
        <Field label="Required languages" hint="Empty: any language.">
          <Tags value={r.lang_required} placeholder="Java, Kotlin" onChange={(v) => update((d) => void (d.rules.lang_required = v))} />
        </Field>
        <Field label="Minimum share of required languages">
          <NumberInput value={Math.round(r.lang_min_ratio * 100)} min={0} max={100} step={5} onChange={(v) => update((d) => void (d.rules.lang_min_ratio = (v ?? 0) / 100))} suffix="%" />
        </Field>
        <Field label="Capped languages" hint="Allowed, but only a small part.">
          <Tags value={r.lang_capped} placeholder="HTML, CSS" onChange={(v) => update((d) => void (d.rules.lang_capped = v))} />
        </Field>
        <Field label="Maximum share of capped languages">
          <NumberInput value={Math.round(r.lang_capped_max_ratio * 100)} min={0} max={100} step={5} onChange={(v) => update((d) => void (d.rules.lang_capped_max_ratio = (v ?? 100) / 100))} suffix="%" />
        </Field>
        <Field label="Source file extensions">
          <Tags value={r.source_extensions} placeholder=".java, .kt" onChange={(v) => update((d) => void (d.rules.source_extensions = v))} />
        </Field>
        <Field label="Minimum source files">
          <NumberInput value={r.min_source_files} min={0} onChange={(v) => update((d) => void (d.rules.min_source_files = v ?? 0))} />
        </Field>
        <Field label="Minimum hours to ship">
          <NumberInput value={r.min_ship_hours} min={0} step={0.5} onChange={(v) => update((d) => void (d.rules.min_ship_hours = v ?? 0))} suffix="h" />
        </Field>
        <Field label="Count Hackatime time from" hint="Empty: all time.">
          <input type="date" className={inputClass} value={r.hackatime_start_date ?? ''} onChange={(e) => update((d) => void (d.rules.hackatime_start_date = e.target.value || null))} />
        </Field>
      </Card>
    </>
  )
}

export function FeaturesStep({ bp, update }: Props) {
  return (
    <>
      <StepHeader step={7} title="Sign-in & extras">
        Who can take part, and the optional parts of the backend.
      </StepHeader>
      <div className="grid gap-4">
        <FeatureCard icon={<UserCheck className="size-5" />} title="Only verified accounts ship" text="Hack Club Auth must report the participant as verified." on={bp.signin.require_verification} onToggle={(v) => update((d) => void (d.signin.require_verification = v))} />
        <FeatureCard icon={<Lock className="size-5" />} title="Open sign-ups" text="New people can create accounts. Turn off to freeze the participant list." on={bp.signin.allow_signups} onToggle={(v) => update((d) => void (d.signin.allow_signups = v))} />
        <FeatureCard icon={<ShoppingBag className="size-5" />} title="Shop" text="Items, orders and fulfilment, paid in your currency." on={bp.modules.shop} onToggle={(v) => update((d) => void (d.modules.shop = v))} />
        <FeatureCard icon={<MessageSquare className="size-5" />} title="Slack" text="Slack events and interactivity endpoints." on={bp.modules.slack} onToggle={(v) => update((d) => void (d.modules.slack = v))} />
        <FeatureCard icon={<Table2 className="size-5" />} title="Airtable sync" text="Keep a copy of ships and orders in an Airtable base." on={bp.modules.airtable} onToggle={(v) => update((d) => void (d.modules.airtable = v))} />
      </div>
    </>
  )
}

const FIELD_TYPES: { id: FieldType; label: string }[] = [
  { id: 'text', label: 'Short text' },
  { id: 'long_text', label: 'Long text' },
  { id: 'url', label: 'Link' },
  { id: 'number', label: 'Number' },
  { id: 'checkbox', label: 'Checkbox' },
  { id: 'select', label: 'Dropdown' },
]

function newField(type: string, existing: ShipField[]): ShipField {
  const label = { text: 'Your question', long_text: 'Tell us more', url: 'Demo video', number: 'Team size', checkbox: 'I agree to the rules', select: 'Pick one' }[type] ?? 'Question'
  let key = keyFrom(label)
  const taken = new Set(existing.map((f) => f.key))
  for (let n = 2; taken.has(key); n++) key = `${keyFrom(label)}_${n}`
  return { key, label, type: type as FieldType, required: false, help: '', options: type === 'select' ? ['Option A', 'Option B'] : [] }
}

export function ShipFormStep({ bp, update }: Props) {
  const fields = bp.ship_fields
  return (
    <>
      <StepHeader step={6} title="Ship form">
        Extra questions participants answer when they ship, on top of the name, description, repo and demo. Required ones
        must be answered before a project can ship. Reviewers see the answers.
      </StepHeader>
      <Card className="@container">
        <Palette items={FIELD_TYPES.map((t) => ({ id: t.id, label: t.label }))} onAdd={(id) => update((d) => void d.ship_fields.push(newField(id, d.ship_fields)))} />
        <div className="mt-3">
          <SortableList
            items={fields}
            keyOf={(f) => f.key}
            onChange={(next) => update((d) => void (d.ship_fields = next))}
            onDropNew={(id, index) => update((d) => void d.ship_fields.splice(index, 0, newField(id, d.ship_fields)))}
            empty="No extra questions. Drag a field type here to add one."
            render={(f, i) => {
              const set = (patch: Partial<ShipField>) => update((d) => void Object.assign(d.ship_fields[i], patch))
              return (
                <div className="grid gap-2">
                  <div className="grid gap-2 @lg:grid-cols-[1fr_9rem_auto] @lg:items-center">
                    <input className={`${inputClass} py-1.5`} value={f.label} aria-label="Question" onChange={(e) => set({ label: e.target.value })} />
                    <select className={`${inputClass} py-1.5`} value={f.type} aria-label="Answer type" onChange={(e) => set({ type: e.target.value as FieldType, options: e.target.value === 'select' && !f.options.length ? ['Option A', 'Option B'] : f.options })}>
                      {FIELD_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                    </select>
                    <label className="flex items-center gap-2 text-sm whitespace-nowrap">
                      <Toggle checked={f.required} label="Required" onChange={(v) => set({ required: v })} /> Required
                    </label>
                  </div>
                  <input className={`${inputClass} py-1.5 text-sm`} value={f.help} placeholder="Help text (optional)" aria-label="Help text" onChange={(e) => set({ help: e.target.value })} />
                  {f.type === 'select' && <Tags value={f.options} placeholder="Add choices" onChange={(v) => set({ options: v })} />}
                  <p className="font-mono text-xs text-stone-400">
                    key: <input className="w-48 bg-transparent font-mono outline-none" value={f.key} aria-label="Field key" onChange={(e) => set({ key: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, '_').slice(0, 31) })} />
                  </p>
                </div>
              )
            }}
          />
        </div>
      </Card>
    </>
  )
}

export function SiteStep({ bp, update }: Props) {
  const fe = bp.frontend
  const set = (patch: Partial<Frontend>) => update((d) => void Object.assign(d.frontend, patch))
  return (
    <>
      <StepHeader step={8} title="Starter site">
        A simple participant site generated next to your backend and served at <code>/app/</code>: sign in, projects with
        your ship form, Hackatime, shipping, the shop and a wallet. Plain HTML and JavaScript, so you can restyle it or
        replace it later.
      </StepHeader>
      <FeatureCard icon={<LayoutTemplate className="size-5" />} title="Generate a starter site" text="Turn off if you’ll build the frontend yourself from the start." on={fe.enabled} onToggle={(v) => set({ enabled: v })} />
      {fe.enabled && (
        <div className="@container mt-4">
        <div className="grid gap-6">
          <Card className="grid gap-4 @xl:grid-cols-2">
            <Field label="Accent colour">
              <div className="flex gap-2">
                <input type="color" className="h-10 w-14 cursor-pointer rounded-lg bg-transparent" value={fe.accent} onChange={(e) => set({ accent: e.target.value })} aria-label="Accent colour" />
                <Text value={fe.accent} onChange={(v) => set({ accent: v })} />
              </div>
            </Field>
            <Field label="Logo" hint="A letter or an emoji. Empty: your program’s first letter.">
              <Text value={fe.logo} placeholder={(bp.program.name || 'Y').slice(0, 1)} onChange={(v) => set({ logo: [...v].slice(0, 2).join('') })} />
            </Field>
            <Field label="Theme">
              <select className={inputClass} value={fe.theme} onChange={(e) => set({ theme: e.target.value as Frontend['theme'] })}>
                <option value="auto">Follow the visitor’s system</option>
                <option value="light">Light</option>
                <option value="dark">Dark</option>
              </select>
            </Field>
            <Field label="Headline" hint="Put | where the coloured second line starts.">
              <Text value={fe.hero_title} onChange={(v) => set({ hero_title: v })} />
            </Field>
            <div className="@xl:col-span-2">
              <Field label="Intro" hint="Empty: your tagline.">
                <Text value={fe.hero_text} placeholder={bp.program.tagline} onChange={(v) => set({ hero_text: v })} />
              </Field>
            </div>
            <div className="flex flex-wrap gap-5 @xl:col-span-2">
              {(['rules', 'shop', 'wallet'] as const).map((k) => (
                <label key={k} className="flex items-center gap-2 text-sm font-medium capitalize">
                  <Toggle checked={fe.sections[k]} label={k} onChange={(v) => update((d) => void (d.frontend.sections[k] = v))} />
                  {k === 'rules' ? 'How it works' : k}
                </label>
              ))}
            </div>
          </Card>
        </div>
        <div className="mt-6">
          <SitePreview bp={bp} />
        </div>
        </div>
      )}
    </>
  )
}

export const STEPS = [
  { key: 'program', label: 'Program', icon: Sparkles, Component: ProgramStep },
  { key: 'payouts', label: 'Payouts', icon: Wallet, Component: PayoutsStep },
  { key: 'events', label: 'Events', icon: CalendarClock, Component: EventsStep },
  { key: 'reviews', label: 'Reviews', icon: Gavel, Component: ReviewsStep },
  { key: 'rules', label: 'Ship rules', icon: ShieldAlert, Component: RulesStep },
  { key: 'ship_form', label: 'Ship form', icon: ClipboardList, Component: ShipFormStep },
  { key: 'features', label: 'Extras', icon: Plus, Component: FeaturesStep },
  { key: 'site', label: 'Starter site', icon: LayoutTemplate, Component: SiteStep },
] as const

function ReviewTeam({ bp, update }: Props) {
  const needed = reviewStageCount(bp.reviews.stages)
  const team = bp.reviews.reviewers ?? []
  const listed = team.length
  const short = listed < needed
  return (
    <Card className="mb-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 className="font-semibold">Review team</h3>
          <p className="text-sm text-stone-500">
            Slack IDs (best: they stay out of your repository) or Hack Club emails. They become reviewers the first time
            they sign in. Each review stage needs a different person, nobody reviews their own project, and the backend
            won’t let admins remove reviewers below this number.
          </p>
        </div>
        <span className={`shrink-0 text-sm tabular-nums ${short ? 'font-semibold text-amber-700' : 'text-stone-500'}`}>
          {listed} / {needed} needed
        </span>
      </div>
      <div className="mt-4">
        <Tags value={team} placeholder="U0123ABCD, reviewer@hackclub.com" onChange={(v) => update((d) => void (d.reviews.reviewers = v))} />
      </div>
      {short && (
        <p className="pop-in mt-2 text-sm text-amber-700">
          Your pipeline has {needed} review stage{needed === 1 ? '' : 's'}: add {needed - listed} more reviewer{needed - listed === 1 ? '' : 's'}, or remove a review stage.
        </p>
      )}
    </Card>
  )
}
