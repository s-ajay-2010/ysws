import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Circle,
  Clock,
  Code2,
  Coins,
  Gavel,
  KeyRound,
  LayoutDashboard,
  ListChecks,
  Lock,
  Plug,
  Rocket,
  ShoppingBag,
  Sparkles,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, NavLink, Navigate, useParams } from 'react-router-dom'
import { api, loginUrl } from '../../lib/api'
import { Button, ButtonLink, Card, ErrorNote, inputClass, Spinner } from '../../components/ui'
import type { Draft } from './form'
import { FrontendSection } from './FrontendSection'
import {
  CurrencySection,
  HackatimeSection,
  IntegrationsSection,
  ProgramSection,
  ReviewsSection,
  RulesSection,
  SigninSection,
  SourceBadge,
} from './sections'
import { ShopSection } from './ShopSection'
import type { SetupData, SetupStatus } from './types'

const ICONS: Record<string, ReactNode> = {
  program: <Sparkles className="size-4" />,
  currency: <Coins className="size-4" />,
  rules: <ListChecks className="size-4" />,
  signin: <KeyRound className="size-4" />,
  hackatime: <Clock className="size-4" />,
  reviews: <Gavel className="size-4" />,
  shop: <ShoppingBag className="size-4" />,
  integrations: <Plug className="size-4" />,
  frontend: <Code2 className="size-4" />,
}

function Shell({ children }: { children: ReactNode }) {
  return <div className="min-h-screen bg-stone-50">{children}</div>
}

function Unlock({ status }: { status: SetupStatus }) {
  const client = useQueryClient()
  const [code, setCode] = useState('')
  const unlock = useMutation({
    mutationFn: () => api('setup/unlock', { method: 'POST', json: { code } }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['setup-status'] }),
  })
  return (
    <Shell>
      <div className="mx-auto grid min-h-screen max-w-md place-items-center px-4">
        <Card className="w-full p-8">
          <div className="grid size-12 place-items-center rounded-2xl bg-orange-600 text-white">
            <Lock className="size-6" />
          </div>
          <h1 className="mt-5 text-2xl font-bold tracking-tight">Program setup</h1>
          {status.admin_exists ? (
            <>
              <p className="mt-2 text-stone-500">
                {status.signed_in
                  ? 'Only organizers can open setup. Ask an admin to give your account the admin role.'
                  : 'Sign in with an organizer account to set up this program.'}
              </p>
              {!status.signed_in && (
                <ButtonLink href={loginUrl('/app/setup')} className="mt-6 w-full">
                  Sign in
                </ButtonLink>
              )}
            </>
          ) : (
            <form
              className="mt-2"
              onSubmit={(e) => {
                e.preventDefault()
                unlock.mutate()
              }}
            >
              <p className="text-stone-500">
                A fresh backend. Enter the setup code to start. Get one by running this on the server:
              </p>
              <pre className="mt-3 rounded-xl bg-stone-900 px-4 py-3 font-mono text-sm text-stone-100">python manage.py setup_code</pre>
              <p className="mt-2 text-sm text-stone-500">
                or set <code className="font-mono">SETUP_CODE</code> in its environment.
              </p>
              <input
                className={`${inputClass} mt-5 font-mono`}
                placeholder="abc123-def456-789abc"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                autoFocus
              />
              {unlock.isError && (
                <div className="mt-3">
                  <ErrorNote error={unlock.error} />
                </div>
              )}
              <Button type="submit" className="mt-4 w-full" loading={unlock.isPending} disabled={!code.trim()}>
                Open setup
              </Button>
            </form>
          )}
        </Card>
      </div>
    </Shell>
  )
}

function Overview({ data, status }: { data: SetupData; status: SetupStatus }) {
  const required = data.checklist.filter((c) => c.required)
  const done = data.checklist.filter((c) => c.done).length
  const ready = required.every((c) => c.done)
  const pct = Math.round((done / data.checklist.length) * 100)
  return (
    <>
      <div className="overflow-hidden rounded-3xl bg-gradient-to-br from-stone-900 to-stone-800 p-8 text-white">
        <div className="flex flex-wrap items-center gap-6">
          <div className="relative grid size-24 place-items-center">
            <svg viewBox="0 0 36 36" className="absolute inset-0 -rotate-90">
              <circle cx="18" cy="18" r="15.5" fill="none" stroke="currentColor" strokeWidth="3" className="text-white/10" />
              <circle
                cx="18"
                cy="18"
                r="15.5"
                fill="none"
                stroke="currentColor"
                strokeWidth="3"
                strokeLinecap="round"
                strokeDasharray={`${(pct / 100) * 97.4} 97.4`}
                className="text-orange-500"
              />
            </svg>
            <span className="text-2xl font-bold tabular-nums">{pct}%</span>
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium text-orange-300">{ready ? 'Ready to launch' : 'Getting set up'}</p>
            <h2 className="mt-1 text-3xl font-bold tracking-tight">
              {ready ? 'Your backend is ready.' : 'A few steps to a working backend.'}
            </h2>
            <p className="mt-2 max-w-xl text-stone-300">
              {ready
                ? 'Sign-in, hours, reviews, payouts and the shop all work. Now build the frontend you want on the API.'
                : 'Fill in each section. Everything saves straight to the live backend: no redeploys, no code.'}
            </p>
          </div>
          {ready && (
            <ButtonLink to="/setup/frontend" size="lg">
              <Rocket className="size-5" /> Build your frontend
            </ButtonLink>
          )}
        </div>
      </div>

      {!status.admin_exists && (
        <Card className="mt-6 bg-amber-50 ring-amber-200">
          <p className="font-semibold">You’re in with a setup code.</p>
          <p className="mt-1 text-sm text-stone-600">
            Connect sign-in, then sign in from this browser to become the admin. After that, only admins can open setup.
          </p>
        </Card>
      )}

      <Card className="mt-6 p-2">
        <ul>
          {data.checklist.map((item) => (
            <li key={item.key}>
              <Link to={`/setup/${item.section}`} className="flex items-center gap-4 rounded-2xl px-4 py-3.5 hover:bg-stone-50">
                {item.done ? (
                  <CheckCircle2 className="size-5 shrink-0 text-emerald-500" />
                ) : (
                  <Circle className="size-5 shrink-0 text-stone-300" />
                )}
                <span className={`flex-1 font-medium ${item.done ? 'text-stone-400 line-through' : ''}`}>{item.label}</span>
                <SourceBadge done={item.done} required={item.required} />
                <ArrowRight className="size-4 text-stone-300" />
              </Link>
            </li>
          ))}
        </ul>
      </Card>
    </>
  )
}

function Sidebar({ data }: { data: SetupData }) {
  const doneBySection = (key: string) => {
    const items = data.checklist.filter((c) => c.section === key)
    if (!items.length) return null
    return items.every((c) => c.done)
  }
  const cls = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm font-medium transition ${isActive ? 'bg-white text-stone-900 shadow-sm ring-1 ring-stone-200' : 'text-stone-600 hover:bg-white/60'}`
  return (
    <nav className="space-y-0.5">
      <NavLink to="/setup" end className={cls}>
        <LayoutDashboard className="size-4" /> Overview
      </NavLink>
      <p className="px-3 pt-4 pb-1 text-xs font-semibold tracking-wider text-stone-400 uppercase">Sections</p>
      {data.sections.map((s) => {
        const done = doneBySection(s.key)
        return (
          <NavLink key={s.key} to={`/setup/${s.key}`} className={cls}>
            <span className="text-stone-400">{ICONS[s.key]}</span>
            <span className="flex-1">{s.label}</span>
            {done !== null && <span className={`size-2 rounded-full ${done ? 'bg-emerald-500' : 'bg-amber-400'}`} />}
          </NavLink>
        )
      })}
    </nav>
  )
}

export default function SetupPage() {
  const { section } = useParams()
  const status = useQuery({ queryKey: ['setup-status'], queryFn: () => api<SetupStatus>('setup/status') })
  const setup = useQuery({
    queryKey: ['setup'],
    queryFn: () => api<SetupData>('setup'),
    enabled: Boolean(status.data?.can_edit),
  })
  // Unsaved edits survive moving between sections.
  const [draft, setDraft] = useState<Draft>({})

  if (status.isPending) return <Spinner />
  if (status.isError) return <ErrorNote error={status.error} />
  if (!status.data.can_edit) return <Unlock status={status.data} />
  if (setup.isPending) return <Spinner label="Loading setup…" />
  if (setup.isError) return <ErrorNote error={setup.error} />

  const data = setup.data
  const props = { data, draft, setDraft, status: status.data }
  const known = !section || data.sections.some((s) => s.key === section)
  if (!known) return <Navigate to="/setup" replace />

  const body: Record<string, ReactNode> = {
    program: <ProgramSection {...props} />,
    currency: <CurrencySection {...props} />,
    rules: <RulesSection {...props} />,
    signin: <SigninSection {...props} />,
    hackatime: <HackatimeSection {...props} />,
    reviews: <ReviewsSection {...props} />,
    shop: <ShopSection data={data} />,
    integrations: <IntegrationsSection {...props} />,
    frontend: <FrontendSection data={data} draft={draft} setDraft={setDraft} />,
  }
  const programName = String(data.fields.find((f) => f.key === 'name')?.value ?? 'YSWS')

  return (
    <Shell>
      <header className="sticky top-0 z-30 border-b border-stone-200/70 bg-stone-50/80 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-3 px-4 sm:px-6">
          <span className="grid size-8 place-items-center rounded-xl bg-orange-600 text-sm font-bold text-white">
            {programName.slice(0, 1)}
          </span>
          <span className="font-bold tracking-tight">{programName}</span>
          <span className="rounded-full bg-stone-900 px-2.5 py-0.5 text-xs font-semibold text-white">Setup</span>
          <div className="ml-auto flex items-center gap-2">
            {status.data.admin_exists && (
              <ButtonLink href="/admin" variant="ghost" size="sm">
                Admin panel
              </ButtonLink>
            )}
            <ButtonLink href="/app/" variant="secondary" size="sm">
              <ArrowLeft className="size-4" /> Participant app
            </ButtonLink>
          </div>
        </div>
      </header>
      <div className="mx-auto grid max-w-7xl gap-8 px-4 py-8 sm:px-6 lg:grid-cols-[14rem_1fr]">
        <aside className="lg:sticky lg:top-24 lg:self-start">
          <Sidebar data={data} />
        </aside>
        <main className="min-w-0">{section ? body[section] : <Overview data={data} status={status.data} />}</main>
      </div>
    </Shell>
  )
}
