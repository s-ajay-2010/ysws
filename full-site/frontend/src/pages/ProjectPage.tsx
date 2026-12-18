import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CircleAlert,
  Clock,
  ExternalLink,
  FolderGit2,
  ImagePlus,
  PartyPopper,
  RefreshCw,
  Rocket,
  Trash2,
  X,
} from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Modal } from '../components/Modal'
import { useToast } from '../components/Toast'
import { Badge, Button, ButtonLink, Card, ErrorNote, Field, inputClass, Spinner } from '../components/ui'
import {
  api,
  ApiError,
  hackatimeConnectUrl,
  type CheckOutcome,
  type HackatimeProject,
  type Project,
  type ShipResult,
} from '../lib/api'
import { date, hours, percent, projectStates } from '../lib/format'
import { useRefreshSession, useSession } from '../lib/session'

const EDITABLE = new Set(['draft', 'needs_checkpoint', 'rejected'])

const ACKNOWLEDGEMENTS = [
  'Anyone can try my project right now from the demo link.',
  'My project has a screenshot (or a video in the README if it’s hard to try).',
  'My description clearly explains what the project does.',
  'Any AI use is declared in my README.',
  'I wrote my README myself; it isn’t AI generated.',
]

const PROBLEM_LABELS: Record<string, string> = {
  repo_url: 'a GitHub repository',
  demo_url: 'a demo link',
  email: 'an email on your Hack Club account',
  slack_id: 'Slack linked to your Hack Club account',
  hackatime: 'at least one Hackatime project',
  hackatime_time: 'some Hackatime time on the linked projects',
}

type Step = 'details' | 'checks' | 'ship'

export default function ProjectPage() {
  const id = Number(useParams().id)
  const project = useQuery({
    queryKey: ['project', id],
    queryFn: () => api<Project>(`projects/${id}/`),
    enabled: Number.isInteger(id),
  })

  if (project.isPending) return <Spinner label="Loading project…" />
  if (project.isError) {
    const missing = project.error instanceof ApiError && project.error.status === 404
    return (
      <div className="py-16 text-center">
        <p className="text-lg font-semibold">{missing ? 'Project not found.' : 'Couldn’t load this project.'}</p>
        <ButtonLink to="/dashboard" variant="secondary" className="mt-6">
          Back to projects
        </ButtonLink>
      </div>
    )
  }
  return <ProjectView project={project.data} />
}

function ProjectView({ project }: { project: Project }) {
  const state = projectStates[project.state]
  const editable = EDITABLE.has(project.state)
  const [step, setStepState] = useState<Step>('details')
  const setStep = (next: Step) => {
    setStepState(next)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  return (
    <div>
      <Link to="/dashboard" className="mb-6 inline-flex items-center gap-1 text-sm text-stone-500 hover:text-stone-900">
        <ArrowLeft className="size-4" /> All projects
      </Link>
      <div className="mb-8 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-3xl font-bold tracking-tight">{project.name}</h1>
            <Badge tone={state.tone}>{state.label}</Badge>
          </div>
          <p className="mt-1 text-stone-500">{state.hint}</p>
        </div>
        <div className="flex gap-2">
          {project.repo_url && (
            <ButtonLink href={project.repo_url} variant="secondary" size="sm">
              <FolderGit2 className="size-4" /> Repo
            </ButtonLink>
          )}
          {project.demo_url && (
            <ButtonLink href={project.demo_url} variant="secondary" size="sm">
              <ExternalLink className="size-4" /> Demo
            </ButtonLink>
          )}
        </div>
      </div>

      {project.reviewer_notes && (
        <Card className="mb-6 bg-amber-50 ring-amber-200">
          <p className="text-sm font-semibold text-amber-900">Notes from your reviewer</p>
          <p className="mt-1 whitespace-pre-line text-amber-900">{project.reviewer_notes}</p>
        </Card>
      )}

      {project.state === 'needs_checkpoint' && project.check_reasons.length > 0 && (
        <Card className="mb-6 bg-amber-50 ring-amber-200">
          <p className="text-sm font-semibold text-amber-900">Why it wasn’t shipped</p>
          <ul className="mt-1 list-disc pl-5 text-amber-900">
            {project.check_reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </Card>
      )}

      {editable ? (
        <>
          <Stepper step={step} onStep={setStep} />
          {step === 'details' && <DetailsStep project={project} onDone={() => setStep('checks')} />}
          {step === 'checks' && <ChecksStep project={project} onBack={() => setStep('details')} onDone={() => setStep('ship')} />}
          {step === 'ship' && <ShipStep project={project} onBack={() => setStep('checks')} onChecks={() => setStep('checks')} />}
          <DangerZone project={project} />
        </>
      ) : (
        <Summary project={project} />
      )}
    </div>
  )
}

function Stepper({ step, onStep }: { step: Step; onStep: (s: Step) => void }) {
  const steps: { key: Step; label: string }[] = [
    { key: 'details', label: 'Details' },
    { key: 'checks', label: 'Checks' },
    { key: 'ship', label: 'Ship' },
  ]
  const current = steps.findIndex((s) => s.key === step)
  return (
    <ol className="mb-8 flex items-center gap-2">
      {steps.map((s, i) => (
        <li key={s.key} className="flex flex-1 items-center gap-2">
          <button
            disabled={i > current}
            onClick={() => onStep(s.key)}
            className={`flex items-center gap-2 rounded-full px-3 py-1.5 text-sm font-medium transition disabled:cursor-default ${
              i === current ? 'bg-stone-900 text-white' : i < current ? 'text-emerald-700 hover:bg-emerald-50' : 'text-stone-400'
            }`}
          >
            <span
              className={`grid size-6 place-items-center rounded-full text-xs ${
                i === current ? 'bg-white text-stone-900' : i < current ? 'bg-emerald-500 text-white' : 'ring-2 ring-stone-200'
              }`}
            >
              {i < current ? <Check className="size-3.5" /> : i + 1}
            </span>
            {s.label}
          </button>
          {i < steps.length - 1 && <span className={`h-0.5 flex-1 rounded ${i < current ? 'bg-emerald-300' : 'bg-stone-200'}`} />}
        </li>
      ))}
    </ol>
  )
}

/* ---------------------------------------------------------------- details */

function DetailsStep({ project, onDone }: { project: Project; onDone: () => void }) {
  const { user } = useSession()
  const client = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState({
    name: project.name,
    description: project.description,
    repo_url: project.repo_url,
    demo_url: project.demo_url,
  })
  const [picked, setPicked] = useState<string[]>(project.hackatime_projects)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})

  const save = useMutation({
    mutationFn: async () => {
      setFieldErrors({})
      const saved = await api<Project>(`projects/${project.id}/`, { method: 'PATCH', json: form })
      const same =
        picked.length === project.hackatime_projects.length && picked.every((n) => project.hackatime_projects.includes(n))
      return same ? saved : api<Project>(`projects/${project.id}/hackatime/`, { method: 'PUT', json: { names: picked } })
    },
    onSuccess: (saved) => {
      client.setQueryData(['project', project.id], saved)
      client.invalidateQueries({ queryKey: ['projects'] })
      toast('Saved.')
      onDone()
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 400) {
        const errors: Record<string, string> = {}
        for (const [key, value] of Object.entries(error.body)) {
          if (Array.isArray(value) && typeof value[0] === 'string') errors[key] = value[0]
        }
        setFieldErrors(errors)
      }
    },
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    save.mutate()
  }
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value })
  const hasFieldErrors = Object.keys(fieldErrors).length > 0

  return (
    <form onSubmit={submit} className="grid gap-6 lg:grid-cols-[1fr_22rem]">
      <Card className="space-y-5">
        <Field label="Project name" error={fieldErrors.name}>
          <input className={inputClass} value={form.name} onChange={set('name')} maxLength={120} required />
        </Field>
        <Field label="Description" hint="What does it do, and what are you proud of?" error={fieldErrors.description}>
          <textarea className={`${inputClass} min-h-28`} value={form.description} onChange={set('description')} />
        </Field>
        <Field label="GitHub repository" hint="Must be public, e.g. https://github.com/you/project" error={fieldErrors.repo_url}>
          <input className={inputClass} value={form.repo_url} onChange={set('repo_url')} placeholder="https://github.com/…" inputMode="url" />
        </Field>
        <Field label="Demo link" hint="Where anyone can try it: a website, a release download, or a video." error={fieldErrors.demo_url}>
          <input className={inputClass} value={form.demo_url} onChange={set('demo_url')} placeholder="https://…" inputMode="url" />
        </Field>
      </Card>
      <div className="space-y-6">
        <CoverPicker project={project} />
        <Card>
          <p className="font-semibold">Hackatime projects</p>
          <p className="mt-1 text-sm text-stone-500">Which of your Hackatime projects count towards this one?</p>
          <div className="mt-4">
            {user?.hackatime_connected ? (
              <HackatimePicker picked={picked} onChange={setPicked} />
            ) : (
              <div className="rounded-2xl bg-orange-50 p-4 text-sm">
                <p>Connect Hackatime so your hours count.</p>
                <ButtonLink href={hackatimeConnectUrl(`/app/projects/${project.id}`)} size="sm" className="mt-3">
                  Connect Hackatime
                </ButtonLink>
              </div>
            )}
          </div>
        </Card>
      </div>
      <div className="flex flex-col items-end gap-3 lg:col-span-2">
        {save.isError && !hasFieldErrors && <ErrorNote error={save.error} />}
        <Button type="submit" size="lg" loading={save.isPending}>
          Save and continue <ArrowRight className="size-4" />
        </Button>
      </div>
    </form>
  )
}

function HackatimePicker({ picked, onChange }: { picked: string[]; onChange: (names: string[]) => void }) {
  const list = useQuery({
    queryKey: ['hackatime-projects'],
    queryFn: () => api<HackatimeProject[]>('hackatime/projects'),
    staleTime: 60_000,
  })
  if (list.isPending) return <p className="text-sm text-stone-400">Loading your Hackatime projects…</p>
  if (list.isError) return <ErrorNote error={list.error} />
  if (!list.data.length) {
    return <p className="text-sm text-stone-500">No Hackatime time yet. Code a bit with Hackatime running, then come back.</p>
  }
  const toggle = (name: string) => onChange(picked.includes(name) ? picked.filter((n) => n !== name) : [...picked, name])
  return (
    <ul className="max-h-72 space-y-1 overflow-y-auto">
      {list.data.map((p) => {
        const on = picked.includes(p.name)
        return (
          <li key={p.name}>
            <button
              type="button"
              onClick={() => toggle(p.name)}
              className={`flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-sm transition ${on ? 'bg-orange-50 ring-1 ring-orange-200' : 'hover:bg-stone-50'}`}
            >
              <span className={`grid size-5 shrink-0 place-items-center rounded-md ${on ? 'bg-orange-600 text-white' : 'ring-2 ring-stone-300'}`}>
                {on && <Check className="size-3.5" />}
              </span>
              <span className="flex-1 truncate">{p.name}</span>
              <span className="text-stone-400 tabular-nums">{hours(p.total_seconds)}</span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

function CoverPicker({ project }: { project: Project }) {
  const client = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const upload = useMutation({
    mutationFn: (file: File | null) => {
      if (!file) return api<Project>(`projects/${project.id}/cover/`, { method: 'DELETE' })
      const body = new FormData()
      body.append('cover', file)
      return api<Project>(`projects/${project.id}/cover/`, { method: 'POST', body })
    },
    onSuccess: (saved) => {
      client.setQueryData(['project', project.id], saved)
      client.invalidateQueries({ queryKey: ['projects'] })
    },
  })
  return (
    <Card className="p-0">
      <button
        type="button"
        onClick={() => input.current?.click()}
        className="group relative block aspect-[16/9] w-full overflow-hidden rounded-t-3xl bg-stone-100"
      >
        {project.cover_url ? (
          <img src={project.cover_url} alt="" className="size-full object-cover" />
        ) : (
          <span className="flex size-full flex-col items-center justify-center gap-2 text-stone-400">
            <ImagePlus className="size-7" />
            <span className="text-sm">Add a screenshot</span>
          </span>
        )}
        <span className="absolute inset-0 grid place-items-center bg-stone-900/0 text-sm font-medium text-white opacity-0 transition group-hover:bg-stone-900/40 group-hover:opacity-100">
          {upload.isPending ? 'Uploading…' : 'Change picture'}
        </span>
      </button>
      <input
        ref={input}
        type="file"
        accept="image/png,image/jpeg,image/gif,image/webp"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) upload.mutate(file)
          e.target.value = ''
        }}
      />
      <div className="flex items-center justify-between px-5 py-3 text-sm">
        <span className="text-stone-500">Cover picture</span>
        {project.cover_url && (
          <button type="button" className="text-red-600 hover:underline" onClick={() => upload.mutate(null)}>
            Remove
          </button>
        )}
      </div>
      {upload.isError && (
        <div className="px-5 pb-4">
          <ErrorNote error={upload.error} />
        </div>
      )}
    </Card>
  )
}

/* ----------------------------------------------------------------- checks */

function Row({ ok, label, detail, warn }: { ok: boolean; label: string; detail?: ReactNode; warn?: boolean }) {
  return (
    <li className="flex gap-3 py-3">
      <span
        className={`mt-0.5 grid size-6 shrink-0 place-items-center rounded-full ${
          ok ? 'bg-emerald-100 text-emerald-700' : warn ? 'bg-amber-100 text-amber-700' : 'bg-red-100 text-red-600'
        }`}
      >
        {ok ? <Check className="size-4" /> : warn ? <CircleAlert className="size-4" /> : <X className="size-4" />}
      </span>
      <div className="min-w-0">
        <p className="font-medium">{label}</p>
        {detail && <div className="text-sm break-words text-stone-500">{detail}</div>}
      </div>
    </li>
  )
}

function ChecksStep({ project, onBack, onDone }: { project: Project; onBack: () => void; onDone: () => void }) {
  const { user } = useSession()
  const client = useQueryClient()
  const [ticked, setTicked] = useState<boolean[]>(ACKNOWLEDGEMENTS.map(() => false))
  const check = useMutation({
    mutationFn: () => api<CheckOutcome>(`projects/${project.id}/check/`, { method: 'POST' }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['project', project.id] }),
  })
  // Fresh results each time the step opens.
  const run = check.mutate
  useEffect(() => {
    run()
  }, [run])

  const outcome = check.data
  const status = outcome?.status ?? project.check_status
  const reasons = outcome?.reasons ?? project.check_reasons
  const ratio = outcome?.metrics.language_ratio ?? project.language_ratio

  const rows = [
    { ok: !!project.repo_url, label: 'GitHub repository', detail: project.repo_url || 'Add one on the details step.' },
    { ok: !!project.demo_url, label: 'Demo link', detail: project.demo_url || 'Add one on the details step.' },
    { ok: !!user?.email, label: 'Email on your Hack Club account', detail: user?.email || 'Add one at auth.hackclub.com, then sign in again.' },
    { ok: !!user?.slack_id, label: 'Slack linked to your Hack Club account', detail: user?.slack_id ? 'Linked.' : 'Link it at auth.hackclub.com, then sign in again.' },
    {
      ok: project.hackatime_projects.length > 0,
      label: 'Hackatime projects linked',
      detail: project.hackatime_projects.join(', ') || 'Pick at least one on the details step.',
    },
    { ok: (project.total_seconds ?? 0) > 0, label: 'Time tracked', detail: hours(project.total_seconds) },
  ]
  const rulesOk = status !== 'fail'
  const allOk = rows.every((r) => r.ok) && rulesOk
  const allTicked = ticked.every(Boolean)

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">Automatic checks</h2>
          <Button variant="ghost" size="sm" onClick={() => check.mutate()} loading={check.isPending}>
            {!check.isPending && <RefreshCw className="size-4" />} Re-run
          </Button>
        </div>
        {check.isError && (
          <div className="mt-3">
            <ErrorNote error={check.error} />
          </div>
        )}
        <ul className="mt-2 divide-y divide-stone-100">
          {rows.map((r) => (
            <Row key={r.label} {...r} />
          ))}
          <Row
            ok={status === 'pass'}
            warn={status === 'inconclusive'}
            label="Program rules"
            detail={
              check.isPending ? (
                'Checking…'
              ) : status === 'pass' ? (
                <>Passed{ratio != null && ratio > 0 ? ` (${percent(ratio)} on-topic code)` : ''}.</>
              ) : status === 'inconclusive' ? (
                'No language data yet, so a reviewer will check this by hand.'
              ) : (
                <ul className="list-disc pl-4">
                  {reasons.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              )
            }
          />
        </ul>
      </Card>
      <Card>
        <h2 className="font-semibold">Before you ship</h2>
        <p className="mt-1 text-sm text-stone-500">Reviewers reject most projects for one of these. Tick each one honestly.</p>
        <ul className="mt-4 space-y-2">
          {ACKNOWLEDGEMENTS.map((text, i) => (
            <li key={text}>
              <label className="flex cursor-pointer gap-3 rounded-xl p-2 hover:bg-stone-50">
                <input
                  type="checkbox"
                  checked={ticked[i]}
                  onChange={() => setTicked(ticked.map((t, j) => (j === i ? !t : t)))}
                  className="mt-0.5 size-5 shrink-0 accent-orange-600"
                />
                <span className="text-sm">{text}</span>
              </label>
            </li>
          ))}
        </ul>
      </Card>
      <div className="flex items-center justify-between lg:col-span-2">
        <Button variant="ghost" onClick={onBack}>
          <ArrowLeft className="size-4" /> Back
        </Button>
        <div className="flex items-center gap-3">
          {!allOk && !check.isPending && <span className="text-sm text-stone-500">Fix the red items first.</span>}
          {allOk && !allTicked && <span className="text-sm text-stone-500">Tick every box to continue.</span>}
          <Button size="lg" onClick={onDone} disabled={!allOk || !allTicked || check.isPending}>
            Continue <ArrowRight className="size-4" />
          </Button>
        </div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------- ship */

function ShipStep({ project, onBack, onChecks }: { project: Project; onBack: () => void; onChecks: () => void }) {
  const { program, rules } = useSession()
  const client = useQueryClient()
  const toast = useToast()
  const [result, setResult] = useState<ShipResult | null>(null)
  const ship = useMutation({
    mutationFn: () => api<ShipResult>(`projects/${project.id}/ship/`, { method: 'POST' }),
    onSuccess: (res) => {
      setResult(res)
      client.invalidateQueries({ queryKey: ['projects'] })
      if (res.state === 'in_review') toast('Shipped! A reviewer will take a look soon.')
    },
  })
  const cappedHours = Math.min((project.total_seconds ?? 0) / 3600, rules.max_hours_per_project ?? Infinity)
  const estimate = Math.round(cappedHours * rules.currency_per_hour)

  if (result?.state === 'in_review') {
    return (
      <Card className="py-14 text-center">
        <PartyPopper className="mx-auto size-12 text-orange-500" />
        <h2 className="mt-4 text-2xl font-bold">Shipped!</h2>
        <p className="mx-auto mt-2 max-w-md text-stone-500">
          Your project is with the reviewers. You’ll get up to {estimate} {program.currency_symbol} when it’s approved.
        </p>
        <Button className="mt-8" onClick={() => client.invalidateQueries({ queryKey: ['project', project.id] })}>
          View project
        </Button>
      </Card>
    )
  }

  let error: ReactNode = null
  if (result?.state === 'needs_checkpoint') {
    error = (
      <>
        <p className="font-semibold">It didn’t meet the program rules:</p>
        <ul className="mt-1 list-disc pl-5">
          {result.check.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      </>
    )
  } else if (ship.error instanceof ApiError && ship.error.fields.length) {
    error = <p>Still missing: {ship.error.fields.map((f) => PROBLEM_LABELS[f] ?? f).join(', ')}.</p>
  } else if (ship.error) {
    error = <p>{ship.error.message}</p>
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
      <Card className="overflow-hidden p-0">
        {project.cover_url && <img src={project.cover_url} alt="" className="aspect-[16/9] w-full object-cover" />}
        <div className="space-y-4 p-6">
          <h2 className="text-xl font-bold">{project.name}</h2>
          <p className="whitespace-pre-line text-stone-600">{project.description || 'No description.'}</p>
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-stone-500">Repository</dt>
              <dd className="truncate font-medium">{project.repo_url}</dd>
            </div>
            <div>
              <dt className="text-stone-500">Demo</dt>
              <dd className="truncate font-medium">{project.demo_url}</dd>
            </div>
            <div>
              <dt className="text-stone-500">Hackatime projects</dt>
              <dd className="font-medium">{project.hackatime_projects.join(', ')}</dd>
            </div>
            <div>
              <dt className="text-stone-500">Time tracked</dt>
              <dd className="font-medium">{hours(project.total_seconds)}</dd>
            </div>
          </dl>
        </div>
      </Card>
      <div className="space-y-4">
        <Card className="bg-orange-50 ring-orange-200">
          <p className="text-sm text-orange-900">If every hour is approved you’ll earn about</p>
          <p className="mt-1 text-4xl font-black text-orange-600 tabular-nums">
            {estimate} <span className="text-lg font-semibold">{program.currency_symbol}</span>
          </p>
          <p className="mt-2 text-xs text-orange-900/70">Reviewers decide the final approved time.</p>
        </Card>
        {error && <div className="rounded-2xl bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
        {result?.state === 'needs_checkpoint' ? (
          <Button size="lg" className="w-full" onClick={onChecks} variant="dark">
            Back to the checks
          </Button>
        ) : (
          <Button size="lg" className="w-full" onClick={() => ship.mutate()} loading={ship.isPending}>
            <Rocket className="size-5" /> Ship it
          </Button>
        )}
        <Button variant="ghost" className="w-full" onClick={onBack}>
          <ArrowLeft className="size-4" /> Back
        </Button>
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- summary */

function Summary({ project }: { project: Project }) {
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
      <Card className="overflow-hidden p-0">
        {project.cover_url && <img src={project.cover_url} alt="" className="aspect-[16/9] w-full object-cover" />}
        <div className="p-6">
          <p className="whitespace-pre-line text-stone-600">{project.description || 'No description.'}</p>
        </div>
      </Card>
      <Card className="space-y-3 text-sm">
        <p className="flex items-center gap-2">
          <Clock className="size-4 text-stone-400" /> {hours(project.total_seconds)} tracked
        </p>
        <p className="text-stone-500">Hackatime: {project.hackatime_projects.join(', ') || '—'}</p>
        <p className="text-stone-500">Last updated {date(project.updated_at)}</p>
        <p className="rounded-xl bg-stone-50 p-3 text-stone-600">
          {project.state === 'in_review'
            ? 'This project is with the reviewers, so it can’t be changed right now.'
            : 'This project is finished. Start a new one to keep earning!'}
        </p>
      </Card>
    </div>
  )
}

function DangerZone({ project }: { project: Project }) {
  const [confirming, setConfirming] = useState(false)
  const navigate = useNavigate()
  const client = useQueryClient()
  const refresh = useRefreshSession()
  const remove = useMutation({
    mutationFn: () => api(`projects/${project.id}/`, { method: 'DELETE' }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['projects'] })
      refresh()
      navigate('/dashboard')
    },
  })
  return (
    <div className="mt-16 border-t border-stone-200 pt-6">
      <Button variant="ghost" size="sm" className="text-red-600" onClick={() => setConfirming(true)}>
        <Trash2 className="size-4" /> Delete project
      </Button>
      <Modal open={confirming} onClose={() => setConfirming(false)} title="Delete this project?">
        <p className="text-stone-600">
          “{project.name}” will be deleted for good, and its Hackatime projects become free to link elsewhere.
        </p>
        <div className="mt-4">
          <ErrorNote error={remove.error} />
        </div>
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirming(false)}>
            Keep it
          </Button>
          <Button variant="danger" onClick={() => remove.mutate()} loading={remove.isPending}>
            Delete
          </Button>
        </div>
      </Modal>
    </div>
  )
}
