import { ArrowRight, ShieldCheck, Sparkles } from 'lucide-react'
import type { ReactNode } from 'react'
import { describeRules } from '../../lib/rules'
import type { Rules } from '../../lib/api'
import { loginUrl } from '../../lib/api'
import { Badge, ButtonLink, Card } from '../../components/ui'
import { CopyBox, effective, SectionForm, type Draft } from './form'
import type { SetupData, SetupStatus } from './types'

type Props = { data: SetupData; draft: Draft; setDraft: (d: Draft) => void; status: SetupStatus }

function Intro({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mb-6">
      <h2 className="text-2xl font-bold tracking-tight">{title}</h2>
      <div className="mt-1 max-w-2xl text-stone-500">{children}</div>
    </div>
  )
}

export function ProgramSection({ data, draft, setDraft }: Props) {
  const name = String(effective(data, draft, 'name') ?? 'YSWS')
  const tagline = String(effective(data, draft, 'tagline') ?? '')
  const channel = String(effective(data, draft, 'slack_channel') ?? '')
  return (
    <>
      <Intro title="Program">Who you are. Shown on every page and sent to Ari with every ship.</Intro>
      <SectionForm
        data={data}
        section="program"
        draft={draft}
        setDraft={setDraft}
        aside={
          <div className="sticky top-6 overflow-hidden rounded-2xl bg-gradient-to-br from-orange-500 to-amber-400 p-5 text-white">
            <p className="text-xs font-semibold tracking-wider uppercase opacity-80">Preview</p>
            <div className="mt-3 flex items-center gap-2">
              <span className="grid size-9 place-items-center rounded-xl bg-white/20 font-bold">{name.slice(0, 1)}</span>
              <span className="text-xl font-bold">{name}</span>
            </div>
            {tagline && <p className="mt-3 text-sm opacity-90">{tagline}</p>}
            {channel && <p className="mt-4 text-xs opacity-80">Questions? {channel}</p>}
          </div>
        }
      />
    </>
  )
}

export function CurrencySection({ data, draft, setDraft }: Props) {
  const symbol = String(effective(data, draft, 'currency_symbol') ?? 'TK')
  const currency = String(effective(data, draft, 'currency_name') ?? 'Tokens')
  const rate = Number(effective(data, draft, 'currency_per_hour') ?? 5)
  const cap = effective(data, draft, 'max_hours_per_project') as number | null
  const examples = [2, 10, 40]
  return (
    <>
      <Intro title="Currency & payouts">
        What participants earn. Approved hours turn into {currency} at your rate; shop prices use the same currency.
      </Intro>
      <SectionForm
        data={data}
        section="currency"
        draft={draft}
        setDraft={setDraft}
        aside={
          <div className="sticky top-6 rounded-2xl bg-stone-50 p-5 ring-1 ring-stone-200">
            <p className="text-xs font-semibold tracking-wider text-stone-500 uppercase">What a project earns</p>
            <ul className="mt-3 space-y-2">
              {examples.map((h) => {
                const paid = cap ? Math.min(h, cap) : h
                return (
                  <li key={h} className="flex justify-between text-sm">
                    <span className="text-stone-500">{h} hours</span>
                    <span className="font-semibold tabular-nums">
                      {(paid * rate).toLocaleString()} {symbol}
                    </span>
                  </li>
                )
              })}
            </ul>
          </div>
        }
      />
    </>
  )
}

const PRESETS: { name: string; blurb: string; values: Draft }[] = [
  {
    name: 'Anything goes',
    blurb: 'Any language, any size.',
    values: {
      lang_required: [],
      lang_min_ratio: 0,
      lang_capped: [],
      lang_capped_max_ratio: 1,
      source_extensions: [],
      min_source_files: 0,
      min_ship_hours: 0,
    },
  },
  {
    name: 'One language',
    blurb: 'Mostly Java, a real codebase.',
    values: {
      lang_required: ['Java'],
      lang_min_ratio: 0.8,
      lang_capped: [],
      lang_capped_max_ratio: 1,
      source_extensions: ['.java'],
      min_source_files: 3,
      min_ship_hours: 5,
    },
  },
  {
    name: 'Real code',
    blurb: 'Any language, but not mostly HTML/CSS.',
    values: {
      lang_required: [],
      lang_min_ratio: 0,
      lang_capped: ['HTML', 'CSS'],
      lang_capped_max_ratio: 0.3,
      source_extensions: [],
      min_source_files: 0,
      min_ship_hours: 3,
    },
  },
  {
    name: 'Game jam',
    blurb: 'Godot, Unity or Love2D games.',
    values: {
      lang_required: ['GDScript', 'C#', 'Lua'],
      lang_min_ratio: 0.5,
      lang_capped: [],
      lang_capped_max_ratio: 1,
      source_extensions: ['.gd', '.cs', '.lua'],
      min_source_files: 2,
      min_ship_hours: 4,
    },
  },
]

export function RulesSection({ data, draft, setDraft }: Props) {
  const get = (k: string) => effective(data, draft, k)
  const rules = {
    lang_required: (get('lang_required') as string[] | null) ?? [],
    lang_min_ratio: Number(get('lang_min_ratio') ?? 0),
    lang_capped: (get('lang_capped') as string[] | null) ?? [],
    lang_capped_max_ratio: Number(get('lang_capped_max_ratio') ?? 1),
    source_extensions: (get('source_extensions') as string[] | null) ?? [],
    min_source_files: Number(get('min_source_files') ?? 0),
    min_ship_hours: Number(get('min_ship_hours') ?? 0),
    max_hours_per_project: (get('max_hours_per_project') as number | null) ?? null,
    require_verification: Boolean(get('require_verification')),
  } as Rules
  // Empty lists in the draft are real values ("no requirement"), so read them directly.
  for (const key of ['lang_required', 'lang_capped', 'source_extensions'] as const) {
    if (Array.isArray(draft[key])) rules[key] = draft[key] as string[]
  }
  const lines = describeRules(rules)
  return (
    <>
      <Intro title="Ship rules">
        What a project must be before it can ship. Checked automatically from Hackatime and the GitHub repo, then shown to
        participants in plain words.
      </Intro>
      <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {PRESETS.map((preset) => (
          <button
            key={preset.name}
            type="button"
            onClick={() => setDraft({ ...draft, ...preset.values })}
            className="rounded-2xl bg-white p-4 text-left ring-1 ring-stone-200 transition hover:ring-2 hover:ring-orange-400"
          >
            <p className="flex items-center gap-1.5 font-semibold">
              <Sparkles className="size-4 text-orange-500" /> {preset.name}
            </p>
            <p className="mt-1 text-sm text-stone-500">{preset.blurb}</p>
          </button>
        ))}
      </div>
      <SectionForm
        data={data}
        section="rules"
        draft={draft}
        setDraft={setDraft}
        intro="Pick a starting point above, then adjust. Nothing changes until you save."
        aside={
          <div className="sticky top-6 rounded-2xl bg-stone-50 p-5 ring-1 ring-stone-200">
            <p className="text-xs font-semibold tracking-wider text-stone-500 uppercase">Participants will read</p>
            {lines.length ? (
              <ul className="mt-3 space-y-2 text-sm">
                {lines.map((line) => (
                  <li key={line} className="flex gap-2">
                    <ArrowRight className="mt-0.5 size-4 shrink-0 text-orange-500" />
                    {line}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-sm text-stone-500">Any project can ship.</p>
            )}
          </div>
        }
      />
    </>
  )
}

export function SigninSection({ data, draft, setDraft, status }: Props) {
  return (
    <>
      <Intro title="Sign-in">
        Participants sign in with Hack Club Auth. Register an OAuth app there, paste this callback URL into it, then paste its
        client id and secret below.
      </Intro>
      <Card className="mb-6">
        <CopyBox label="Callback URL" value={data.links.hackclub_callback} hint="Add it to your Hack Club Auth app’s redirect URIs." />
      </Card>
      <SectionForm data={data} section="signin" draft={draft} setDraft={setDraft} />
      {!status.admin_exists && (
        <Card className="mt-6 bg-orange-50 ring-orange-200">
          <div className="flex flex-wrap items-center gap-4">
            <ShieldCheck className="size-8 text-orange-600" />
            <div className="min-w-0 flex-1">
              <p className="font-semibold">Claim the first admin account</p>
              <p className="text-sm text-stone-600">
                {status.signin_ready
                  ? 'Sign in from this browser: your account becomes the program’s admin, and this setup code stops working.'
                  : 'Save the client id and secret first, then sign in from this browser to become the admin.'}
              </p>
            </div>
            <ButtonLink href={loginUrl('/app/setup')} variant={status.signin_ready ? 'primary' : 'secondary'}>
              Sign in & claim
            </ButtonLink>
          </div>
        </Card>
      )}
    </>
  )
}

export function HackatimeSection({ data, draft, setDraft }: Props) {
  return (
    <>
      <Intro title="Hackatime">
        Hours come from Hackatime. Create an OAuth app in Hackatime with this callback URL, then paste its credentials.
      </Intro>
      <Card className="mb-6">
        <CopyBox label="Callback URL" value={data.links.hackatime_callback} />
      </Card>
      <SectionForm data={data} section="hackatime" draft={draft} setDraft={setDraft} />
    </>
  )
}

export function ReviewsSection({ data, draft, setDraft }: Props) {
  const external = effective(data, draft, 'review_backend') === 'external'
  return (
    <>
      <Intro title="Reviews">
        Shipped projects are reviewed before anyone is paid. Review them yourselves in the admin panel, or send them to Hack
        Club’s Ari.
      </Intro>
      <SectionForm
        data={data}
        section="reviews"
        keys={external ? undefined : ['review_backend']}
        draft={draft}
        setDraft={setDraft}
        aside={
          external ? (
            <CopyBox label="Ari webhook URL" value={data.links.ari_webhook} hint="Give this to Ari so decisions come back here." />
          ) : (
            <div className="rounded-2xl bg-stone-50 p-5 text-sm text-stone-600 ring-1 ring-stone-200">
              Reviewers approve or reject ships in the <a className="font-medium text-orange-700 underline" href={data.links.admin_panel}>admin panel</a>. Make
              someone a reviewer from its Users page.
            </div>
          )
        }
      />
    </>
  )
}

export function IntegrationsSection({ data, draft, setDraft }: Props) {
  return (
    <>
      <Intro title="Integrations">Optional. Slack for commands and events, Airtable for a synced copy of ships and orders.</Intro>
      <Card className="mb-6 grid gap-4 md:grid-cols-2">
        <CopyBox label="Slack events URL" value={data.links.slack_events} />
        <CopyBox label="Slack interactivity URL" value={data.links.slack_interactive} />
      </Card>
      <SectionForm data={data} section="integrations" draft={draft} setDraft={setDraft} />
    </>
  )
}

export function SourceBadge({ done, required }: { done: boolean; required: boolean }) {
  if (done) return <Badge tone="green">Done</Badge>
  return required ? <Badge tone="amber">Needed</Badge> : <Badge tone="stone">Optional</Badge>
}
