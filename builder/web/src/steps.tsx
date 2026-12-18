import {
  ArrowDown,
  ArrowUp,
  Award,
  CalendarClock,
  Flame,
  Gavel,
  Lock,
  MessageSquare,
  Plus,
  Rocket,
  ShieldAlert,
  ShoppingBag,
  Sparkles,
  Table2,
  Trash2,
  UserCheck,
  Wallet,
} from 'lucide-react'
import { STAGE_LABELS, slugify, type Blueprint, type Stage } from './blueprint'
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

export function PayoutsStep({ bp, update }: Props) {
  const c = bp.currency
  const m = bp.multipliers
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
        <FeatureCard
          icon={<Award className="size-5" />}
          title="Reviewer quality score"
          text="Reviewers rate each ship; the score multiplies its payout."
          on={m.quality.enabled}
          onToggle={(v) => update((d) => void (d.multipliers.quality.enabled = v))}
        >
          <Field label="Lowest">
            <NumberInput value={m.quality.min} step={0.05} min={0} onChange={(v) => update((d) => void (d.multipliers.quality.min = v ?? 0))} suffix="×" />
          </Field>
          <Field label="Highest">
            <NumberInput value={m.quality.max} step={0.05} min={0} onChange={(v) => update((d) => void (d.multipliers.quality.max = v ?? 1))} suffix="×" />
          </Field>
          <Field label="Default">
            <NumberInput value={m.quality.default} step={0.05} min={0} onChange={(v) => update((d) => void (d.multipliers.quality.default = v ?? 1))} suffix="×" />
          </Field>
        </FeatureCard>
        <FeatureCard
          icon={<Rocket className="size-5" />}
          title="First-ship bonus"
          text="Extra on a participant’s first approved project."
          on={m.first_ship.enabled}
          onToggle={(v) => update((d) => void (d.multipliers.first_ship.enabled = v))}
        >
          <Field label="Multiplier">
            <NumberInput value={m.first_ship.multiplier} step={0.1} min={0} onChange={(v) => update((d) => void (d.multipliers.first_ship.multiplier = v ?? 1))} suffix="×" />
          </Field>
        </FeatureCard>
        <FeatureCard
          icon={<Flame className="size-5" />}
          title="Streak bonus"
          text="More for each approved ship in a row. A rejection resets it."
          on={m.streak.enabled}
          onToggle={(v) => update((d) => void (d.multipliers.streak.enabled = v))}
        >
          <Field label="Added per ship">
            <NumberInput value={m.streak.step} step={0.05} min={0} onChange={(v) => update((d) => void (d.multipliers.streak.step = v ?? 0))} suffix="×" />
          </Field>
          <Field label="Up to">
            <NumberInput value={m.streak.max} step={0.1} min={1} onChange={(v) => update((d) => void (d.multipliers.streak.max = v ?? 1))} suffix="×" />
          </Field>
        </FeatureCard>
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
  const on = bp.multipliers.events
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
        onToggle={(v) => update((d) => void (d.multipliers.events = v))}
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
            className="flex w-full items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-stone-200 py-4 text-sm font-medium text-stone-500 hover:border-orange-300 hover:text-orange-700"
          >
            <Plus className="size-4" /> Add an event
          </button>
        </div>
      )}
    </>
  )
}

export function ReviewsStep({ bp, update }: Props) {
  const own = bp.reviews.mode === 'own'
  const stages = bp.reviews.stages
  const hasFraud = stages.includes('fraud')
  const move = (i: number, by: number) =>
    update((d) => {
      const s = d.reviews.stages
      const j = i + by
      if (j < 0 || j >= s.length) return
      ;[s[i], s[j]] = [s[j], s[i]]
    })
  const f = bp.fraud
  return (
    <>
      <StepHeader step={4} title="Reviews">
        Who decides whether a ship gets paid. Use Hack Club’s Ari, or run your own reviews with a built-in reviewer panel
        and API.
      </StepHeader>
      <div className="mb-6 grid gap-3 sm:grid-cols-2">
        {(
          [
            ['own', 'Our own reviewers', 'Two-reviewer approval, fraud checks, a reviewer panel and API in your backend.'],
            ['ari', 'Hack Club’s Ari', 'Ships go to Ari; its decisions come back by webhook.'],
          ] as const
        ).map(([mode, title, text]) => (
          <button
            key={mode}
            type="button"
            onClick={() => update((d) => void (d.reviews.mode = mode))}
            className={`rounded-2xl p-5 text-left ring-1 transition ${bp.reviews.mode === mode ? 'bg-stone-900 text-stone-50 ring-stone-900' : 'bg-surface ring-stone-200 hover:ring-orange-300'}`}
          >
            <p className="font-semibold">{title}</p>
            <p className={`mt-1 text-sm ${bp.reviews.mode === mode ? 'text-stone-300' : 'text-stone-500'}`}>{text}</p>
          </button>
        ))}
      </div>

      {own && (
        <>
          <Card className="mb-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="font-semibold">Review order</h3>
                <p className="text-sm text-stone-500">
                  Every ship goes through these in order. The 1st and 2nd pass are always two different reviewers.
                </p>
              </div>
              <label className="flex items-center gap-3 text-sm font-medium">
                <Toggle
                  checked={hasFraud}
                  label="Fraud check stage"
                  onChange={(v) =>
                    update((d) => {
                      d.reviews.stages = v ? (['fraud', ...d.reviews.stages.filter((s) => s !== 'fraud')] as Stage[]) : d.reviews.stages.filter((s) => s !== 'fraud')
                    })
                  }
                />
                Fraud check stage
              </label>
            </div>
            <ol className="mt-5 flex flex-col gap-2 @2xl:flex-row @2xl:items-center">
              {stages.map((stage, i) => (
                <li key={stage} className="flex items-center gap-2 @2xl:contents">
                  <div className={`flex flex-1 items-center gap-3 rounded-2xl p-3 ring-1 ${stage === 'fraud' ? 'bg-red-50 ring-red-200' : 'bg-stone-50 ring-stone-200'}`}>
                    <span className="grid size-7 place-items-center rounded-full bg-surface text-sm font-bold ring-1 ring-stone-200">{i + 1}</span>
                    <span className="flex-1 font-medium whitespace-nowrap">{STAGE_LABELS[stage]}</span>
                    <button type="button" aria-label={`Move ${STAGE_LABELS[stage]} earlier`} disabled={i === 0} onClick={() => move(i, -1)} className="rounded-lg p-1 text-stone-400 hover:bg-surface hover:text-stone-800 disabled:opacity-30">
                      <ArrowUp className="size-4" />
                    </button>
                    <button type="button" aria-label={`Move ${STAGE_LABELS[stage]} later`} disabled={i === stages.length - 1} onClick={() => move(i, 1)} className="rounded-lg p-1 text-stone-400 hover:bg-surface hover:text-stone-800 disabled:opacity-30">
                      <ArrowDown className="size-4" />
                    </button>
                  </div>
                  {i < stages.length - 1 && <span className="hidden text-stone-300 @2xl:block">→</span>}
                </li>
              ))}
            </ol>
            <div className="mt-5 grid gap-4 @xl:grid-cols-2">
              <Field label="A claim lasts at most" hint="Closing the review tab hands it back at once; this caps it otherwise (at least 5 minutes).">
                <DurationInput minutes={bp.reviews.claim_minutes} min={5} onChange={(v) => update((d) => void (d.reviews.claim_minutes = v))} />
              </Field>
              <Field label="Keep unsaved reviews for" hint="Saved on the server, so they follow the reviewer to another device and survive an accidental close. 0 turns it off.">
                <DurationInput minutes={bp.reviews.draft_minutes} onChange={(v) => update((d) => void (d.reviews.draft_minutes = v))} />
              </Field>
            </div>
          </Card>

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
      <StepHeader step={6} title="Sign-in & extras">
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

export const STEPS = [
  { key: 'program', label: 'Program', icon: Sparkles, Component: ProgramStep },
  { key: 'payouts', label: 'Payouts', icon: Wallet, Component: PayoutsStep },
  { key: 'events', label: 'Events', icon: CalendarClock, Component: EventsStep },
  { key: 'reviews', label: 'Reviews', icon: Gavel, Component: ReviewsStep },
  { key: 'rules', label: 'Ship rules', icon: ShieldAlert, Component: RulesStep },
  { key: 'features', label: 'Extras', icon: Plus, Component: FeaturesStep },
] as const
