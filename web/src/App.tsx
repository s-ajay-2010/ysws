import { AlertCircle, ArrowLeft, ArrowRight, Check, ChevronDown, X, Download, ExternalLink, FileJson, GitBranch, Loader2, LogOut, PackageCheck } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AccountMenu, HistoryPage, NdaScreen } from './account'
import { AdminPage } from './admin'
import { Home } from './home'
import { Landing } from './landing'
import { Tour, hasToured, type TourStop } from './tour'
import { SitePreview } from './preview'
import { ApiError, createRepo, downloadZip, getGeneration, githubLogout, githubMe, loadConfig, validate, type Config, type Created, type GitHubMe, type Validation } from './api'
import { BACKENDS, slugify, withDefaults, type BackendKey, type Blueprint } from './blueprint'
import { ShippingLabel } from './label'
import { useDraft } from './drafts'
import type { Preset } from './presets'
import { STEPS, type Update } from './steps'
import { Button, Card, ConfirmDialog, Field, GithubMark as Github, StepHeader, Text, Toggle, inputClass } from './ui'

const CREATE = STEPS.length

function useValidation(bp: Blueprint | null) {
  const [result, setResult] = useState<Validation | null>(null)
  const [pending, setPending] = useState(false)
  useEffect(() => {
    if (!bp) return
    setPending(true)
    const timer = setTimeout(() => {
      validate(bp)
        .then(setResult)
        .catch(() => setResult(null))
        .finally(() => setPending(false))
    }, 350)
    return () => clearTimeout(timer)
  }, [bp])
  return { result, pending }
}

/** Which step fixes a validation error ("section.key: message" or an env name). */
const ERROR_STEPS: [RegExp, string][] = [
  [/^(program\.|PROGRAM_)/, 'program'],
  [/^(currency\.|payouts|multipliers|CURRENCY_|MAX_HOURS)/, 'payouts'],
  [/^events/, 'events'],
  [/^(reviews|reviewer_pay|NDA_)/, 'reviews'],
  [/^(rules\.|fraud|LANG_|SOURCE_|MIN_|HACKATIME)/, 'rules'],
  [/^ship_fields/, 'ship_form'],
  [/^(modules|signin|ALLOW_|REQUIRE_)/, 'features'],
  [/^frontend/, 'site'],
]

function problem(error: string) {
  const at = error.indexOf(': ')
  const text = at > 0 ? error.slice(at + 2) : error
  const step = STEPS.findIndex((st) => st.key === ERROR_STEPS.find(([re]) => re.test(error))?.[1])
  return { text: text.charAt(0).toUpperCase() + text.slice(1), step }
}

function Preview({ bp, validation, pending, language, onOpenSite, onGo }: { bp: Blueprint; validation: Validation | null; pending: boolean; language: string; onOpenSite: () => void; onGo: (step: number) => void }) {
  const [showJson, setShowJson] = useState(false)
  const errors = validation && !validation.ok ? validation.errors : []
  return (
    <div className="space-y-4">
      <div data-tour="summary">
        <ShippingLabel
          bp={bp}
          language={language}
          ready={!pending && Boolean(validation?.ok)}
          status={
            pending ? (
              <span className="flex items-center gap-1"><Loader2 className="size-3 animate-spin" /> Checking</span>
            ) : errors.length ? (
              <span className="font-bold text-amber-700">{errors.length} to fix before it ships</span>
            ) : validation?.ok ? (
              <span className="text-emerald-700">Ready to create</span>
            ) : null
          }
        >
          {errors.length > 0 ? (
            <ul className="pop-in -mx-2 space-y-0.5">
              {errors.map((e) => {
                const { text, step } = problem(e)
                return (
                  <li key={e}>
                    <button
                      type="button"
                      disabled={step < 0}
                      onClick={() => onGo(step)}
                      className="group flex w-full items-start gap-2 rounded-xl px-2 py-1.5 text-left text-sm hover:bg-stone-100 disabled:cursor-default disabled:hover:bg-transparent"
                    >
                      <AlertCircle className="mt-0.5 size-4 shrink-0 text-amber-600" />
                      <span className="min-w-0 flex-1">{text}</span>
                      {step >= 0 && <span className="shrink-0 text-xs text-stone-500 group-hover:text-stone-900">Fix in {STEPS[step].label}</span>}
                    </button>
                  </li>
                )
              })}
            </ul>
          ) : undefined}
        </ShippingLabel>
      </div>
      <details data-tour="details" className="group rounded-3xl bg-surface surface-raised [&::-webkit-details-marker]:hidden">
        <summary className="flex cursor-pointer list-none items-center justify-between px-5 py-3.5 text-sm font-medium text-stone-600 hover:text-stone-900">
          Site preview & API
          <ChevronDown className="size-4 text-stone-400 transition group-open:rotate-180" />
        </summary>
        <div className="pop-in space-y-4 px-5 pb-5">
          {bp.frontend.enabled && <SitePreview bp={bp} compact onExpand={onOpenSite} />}
          {validation && (
            <div>
              <p className="text-sm font-bold text-stone-600">{validation.endpoints.length} endpoints</p>
              <ul className="mt-2 max-h-64 space-y-1 overflow-y-auto">
                {validation.endpoints.map((e) => (
                  <li key={e.method + e.path} className="flex gap-2 text-xs">
                    <span className="w-16 shrink-0 font-mono font-semibold text-accent-700">{e.method}</span>
                    <span className="truncate font-mono" title={e.what}>{e.path}</span>
                  </li>
                ))}
              </ul>
              <button type="button" className="mt-3 flex items-center gap-1.5 text-xs font-medium text-stone-500 hover:text-stone-900" onClick={() => setShowJson((v) => !v)}>
                <FileJson className="size-3.5" /> {showJson ? 'Hide' : 'Show'} ysws.json
              </button>
              {showJson && <pre className="mt-2 max-h-80 overflow-auto rounded-xl bg-stone-100 p-3 text-[11px] leading-relaxed">{JSON.stringify(validation.ysws, null, 2)}</pre>}
            </div>
          )}
        </div>
      </details>
    </div>
  )
}

const TOUR: TourStop[] = [
  { target: 'steps', title: 'Your steps', text: 'Each step sets up one part of your backend: payouts, reviews, the ship form and more. Go in order, or jump to any of them.' },
  { target: 'form', title: 'Fill in the details', text: 'Each field says what it does. Your choices save as you go, so you can leave and come back.' },
  { target: 'next', title: 'Next', text: 'Moves on to the next step. Back takes you to the one before.' },
  { target: 'summary', title: 'Your backend, live', text: 'Updates with every choice. Anything that needs fixing shows here: click it to jump to the field.' },
  { target: 'details', title: 'Site preview & API', text: 'Open this to see the starter site participants will use, every endpoint, and the ysws.json your choices make.' },
  { target: 'create', title: 'Create', text: 'Once the summary says Ready, this step creates a GitHub repository with your backend, or a zip to download.' },
  { target: 'account', title: 'You', text: 'Your backends, starting over, light or dark, and this tour again if you want it.' },
]

function CreateStep({ bp, config, validation, language, onLanguage }: { bp: Blueprint; config: Config; validation: Validation | null; language: BackendKey; onLanguage: (k: BackendKey) => void }) {
  const [me, setMe] = useState<GitHubMe | null>(null)
  const [owner, setOwner] = useState('')
  const slug = bp.program.slug || slugify(bp.program.name)
  const [name, setName] = useState(`${slug}-backend`)
  const [isPrivate, setIsPrivate] = useState(true)
  const [busy, setBusy] = useState<'create' | 'zip' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [created, setCreated] = useState<Created | null>(null)

  const refresh = useCallback(() => {
    if (!config.github_enabled) return
    githubMe().then((data) => {
      setMe(data)
      if (data.connected) setOwner((o) => o || data.login)
    }).catch(() => setMe({ connected: false }))
  }, [config.github_enabled])
  useEffect(refresh, [refresh])

  const ready = Boolean(validation?.ok)
  const run = async (kind: 'create' | 'zip') => {
    setBusy(kind)
    setError(null)
    try {
      if (kind === 'zip') await downloadZip(bp, slug)
      else setCreated(await createRepo(bp, { owner, name, private: isPrivate }))
    } catch (e) {
      // Signed out of GitHub, or it needs more permissions: show "Connect" again.
      if (e instanceof ApiError && e.status === 401) refresh()
      setError(e instanceof ApiError && e.errors.length ? `${e.message} ${e.errors.join('; ')}` : (e as Error).message)
    } finally {
      setBusy(null)
    }
  }

  if (created) {
    return (
      <Card className="p-10 text-center">
        <div className="mx-auto grid size-16 place-items-center rounded-full bg-emerald-100 text-emerald-600"><PackageCheck className="size-8" /></div>
        <h2 className="mt-5 text-3xl font-bold tracking-tight">Your backend is on GitHub</h2>
        <p className="mt-2 text-stone-500">{created.files} files in one commit at <span className="font-mono">{created.full_name}</span>. Its README has the deploy steps.</p>
        <div className="mt-6 flex justify-center gap-3">
          <a href={created.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 rounded-full bg-stone-900 px-5 py-2.5 text-sm font-medium text-stone-50 hover:bg-stone-700">
            Open the repository <ExternalLink className="size-4" />
          </a>
          <Button variant="secondary" onClick={() => setCreated(null)}>Make another</Button>
        </div>
      </Card>
    )
  }

  return (
    <>
      <StepHeader step={CREATE + 1} title="Create your backend">
        Connect GitHub and we’ll create a repository with your backend in it: your settings baked into ysws.json, a README
        with deploy steps, and CI. Or download it as a zip.
      </StepHeader>
      {!ready && <p className="mb-4 rounded-2xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-amber-200">Fix the items on the label first. Each one links to its step.</p>}

      <fieldset className="mb-6">
        <legend className="mb-2 text-sm font-bold">Language</legend>
        <div role="radiogroup" aria-label="Language" className="grid gap-2">
          {BACKENDS.map((b) => {
            const on = language === b.key
            return (
              <button
                key={b.key}
                type="button"
                role="radio"
                aria-checked={on}
                disabled={!b.ready}
                onClick={() => onLanguage(b.key)}
                className={`flex items-start gap-3 rounded-2xl p-4 text-left transition ${on ? 'bg-surface ring-2 ring-accent-600' : 'bg-surface surface-raised hover:bg-stone-100'} disabled:bg-stone-100 disabled:shadow-none`}
              >
                <span className={`mt-1 grid size-4 shrink-0 place-items-center rounded-full ring-2 ${on ? 'ring-accent-600' : 'ring-stone-300'}`}>
                  {on && <span className="size-2 rounded-full bg-accent-600" />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-baseline gap-x-2">
                    <span className="font-bold">{b.name}</span>
                    <span className="text-sm text-stone-500">{b.framework}</span>
                    {!b.ready && <span className="ml-auto rounded-full bg-stone-200 px-2 text-xs text-stone-600">Soon</span>}
                  </span>
                  <span className="mt-0.5 block text-sm text-stone-500">{b.text}</span>
                </span>
              </button>
            )
          })}
        </div>
      </fieldset>

      <Card className="mb-6">
        {!config.github_enabled ? (
          <p className="text-sm text-stone-500">GitHub isn’t set up on this builder (no GitHub OAuth app configured), so download the zip instead.</p>
        ) : !me ? (
          <Loader2 className="size-5 animate-spin text-stone-400" />
        ) : !me.connected ? (
          <div className="flex flex-wrap items-center gap-4">
            <div className="grid size-12 place-items-center rounded-2xl bg-stone-900 text-stone-50"><Github className="size-6" /></div>
            <div className="min-w-0 flex-1">
              <p className="font-semibold">Connect your GitHub account</p>
              <p className="text-sm text-stone-500">We ask to create repositories for you, add their CI workflow, and see your organizations. Your token stays on our server and expires with your session.</p>
            </div>
            <a href="/api/github/login" className="inline-flex items-center gap-2 rounded-full bg-stone-900 px-5 py-2.5 text-sm font-medium text-stone-50 hover:bg-stone-700">
              <Github className="size-4" /> Connect GitHub
            </a>
          </div>
        ) : (
          <>
            <div className="flex items-center gap-3">
              <img src={me.avatar_url} alt="" className="size-10 rounded-full" />
              <div className="min-w-0 flex-1">
                <p className="font-semibold">Connected as {me.login}</p>
                <p className="text-sm text-stone-500">Pick where the repository goes.</p>
              </div>
              <Button variant="ghost" onClick={() => githubLogout().then(refresh)}><LogOut className="size-4" /> Disconnect</Button>
            </div>
            <div className="mt-5 grid gap-4 sm:grid-cols-[1fr_1.5fr_auto] sm:items-end">
              <Field label="Owner">
                <select className={inputClass} value={owner} onChange={(e) => setOwner(e.target.value)}>
                  {me.owners.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              </Field>
              <Field label="Repository name">
                <Text value={name} onChange={setName} />
              </Field>
              <label className="mb-2.5 flex items-center gap-3 text-sm font-medium">
                <Toggle checked={isPrivate} onChange={setIsPrivate} label="Private repository" /> Private
              </label>
            </div>
            <Button className="mt-5 w-full py-3" loading={busy === 'create'} disabled={!ready || !name || !owner || busy !== null} onClick={() => run('create')}>
              <GitBranch className="size-4" /> Create {owner}/{name}
            </Button>
          </>
        )}
      </Card>

      <Card className="flex flex-wrap items-center gap-4">
        <Download className="size-6 text-stone-400" />
        <div className="min-w-0 flex-1">
          <p className="font-semibold">Download instead</p>
          <p className="text-sm text-stone-500">The same backend as a zip, to push wherever you like.</p>
        </div>
        <Button variant="secondary" loading={busy === 'zip'} disabled={!ready || busy !== null} onClick={() => run('zip')}>
          <Download className="size-4" /> {slug}-backend.zip
        </Button>
      </Card>
      {error && <p className="mt-4 rounded-2xl bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
    </>
  )
}

export default function App() {
  const [config, setConfig] = useState<Config | null>(null)
  const [failed, setFailed] = useState(false)
  const { bp, setBp, replace, synced, notice, clearNotice } = useDraft(config?.account ?? null, config?.defaults ?? null)
  const [step, setStep] = useState(0)
  const [view, setView] = useState<'home' | 'build' | 'history' | 'admin'>('home')
  const [touring, setTouring] = useState(false)
  const [language, setLanguage] = useState<BackendKey>('django')
  // Set when an action would replace a named draft: 'new' (New backend) or 'reset' (Start over).
  const [confirming, setConfirming] = useState<null | 'new' | 'reset'>(null)
  const [preset, setPreset] = useState<Preset | undefined>(undefined)
  const top = useRef<HTMLDivElement>(null)

  const reload = useCallback(() => {
    loadConfig()
      .then((c) => {
        setConfig(c)
        const params = new URLSearchParams(window.location.search)
        // Back from GitHub: open the last step.
        if (params.get('github')) {
          setStep(CREATE)
          setView('build')
        }
        if (params.get('github') || params.get('signin')) window.history.replaceState(null, '', window.location.pathname)
      })
      .catch(() => setFailed(true))
  }, [])
  useEffect(reload, [reload])
  useEffect(() => {
    window.addEventListener('builder:gate', reload)
    return () => window.removeEventListener('builder:gate', reload)
  }, [reload])

  const openGeneration = async (id: number) => {
    if (!config) return
    const g = await getGeneration(id)
    replace(withDefaults(g.blueprint as Partial<Blueprint>, config.defaults))
    setView('build')
    go(0)
  }


  const startBuilding = (fresh: boolean, preset?: Preset) => {
    if (fresh && config) {
      const next = structuredClone(config.defaults)
      preset?.apply(next)
      replace(next)
    }
    setView('build')
    setStep(0)
    window.scrollTo({ top: 0 })
    // First time in the builder: walk through it once.
    if (!hasToured()) startTour()
  }

  // After the builder has drawn, so the tour finds what it points at.
  const startTour = () => setTimeout(() => setTouring(true), 350)

  const update: Update = useCallback((fn) => {
    setBp((prev) => {
      if (!prev) return prev
      const next = structuredClone(prev)
      fn(next)
      return next
    })
  }, [])

  const gated = !config?.account || (config.nda.required && config.nda.signed !== true)
  const { result, pending } = useValidation(gated ? null : bp)
  const go = (n: number) => {
    setStep(n)
    top.current?.scrollIntoView({ behavior: 'smooth' })
  }
  const Current = useMemo(() => (step < CREATE ? STEPS[step].Component : null), [step])
  // How many validation errors each step owns, for the step list.
  const fixes = useMemo(() => {
    const counts = Array(CREATE + 1).fill(0) as number[]
    for (const e of result && !result.ok ? result.errors : []) {
      const at = problem(e).step
      if (at >= 0) counts[at] += 1
    }
    return counts
  }, [result])

  if (failed) return <div className="grid min-h-screen place-items-center text-stone-500">The builder’s server isn’t answering. Try again in a moment.</div>
  const spinner = <div className="grid min-h-screen place-items-center"><Loader2 className="size-6 animate-spin text-stone-400" /></div>
  if (!config) return spinner
  // Signed out (or not past the NDA): the gate, before anything waits on a draft.
  if (!config.account) return <Landing config={config} onSignedIn={reload} />
  if (config.nda.required && config.nda.signed !== true) return <NdaScreen config={config} onRetry={reload} />
  if (!bp) return spinner
  const namedDraft = !!bp.program.name.trim()

  return (
    <div className="min-h-screen" ref={top}>
      <header className="sticky top-0 z-30 border-b border-stone-200/60 bg-stone-50/75 backdrop-blur-xl backdrop-saturate-150">
        <div className="flex h-16 items-center gap-3 px-4 sm:px-6">
          <button type="button" onClick={() => setView('home')} className="flex items-center gap-3 rounded-xl" aria-label="Home">
            <span className="grid size-8 place-items-center rounded-xl bg-accent-600 text-sm font-bold text-white">Y</span>
            <span className="text-lg font-semibold tracking-tight whitespace-nowrap">YSWS Builder</span>
          </button>
          {view === 'build' && (
            <span className="hidden min-w-0 truncate text-sm text-stone-400 sm:block">
              / {bp.program.name || 'New backend'}
              <span className="ml-2 text-xs text-stone-400" title={synced === 'offline' ? 'Saved in this browser; it will reach your other devices once the server answers.' : 'Saved to your account, so it follows you to other devices.'}>
                {synced === 'saving' ? '· Saving…' : synced === 'offline' ? '· Saved here only' : '· Saved'}
              </span>
            </span>
          )}
          <div className="ml-auto" />
          <div data-tour="account" className="rounded-full">
          <AccountMenu
            account={config.account}
            onTour={() => {
              setView('build')
              startTour()
            }}
            onSignedOut={reload}
            onHistory={() => setView('history')}
            onAdmin={() => setView('admin')}
            onStartOver={() => setConfirming('reset')}
          />
          </div>
        </div>
      </header>

      {view === 'home' ? (
        <Home
          account={config.account}
          draftName={namedDraft ? bp.program.name : null}
          onNew={(p) => {
            setPreset(p)
            if (namedDraft) setConfirming('new')
            else startBuilding(true, p)
          }}
          onContinue={() => startBuilding(false)}
          onOpen={openGeneration}
          onAll={() => setView('history')}
        />
      ) : view === 'admin' && config.account.is_admin ? (
        <div className="swap-in mx-auto max-w-4xl px-4 py-8 sm:px-6">
          <AdminPage />
        </div>
      ) : view === 'history' ? (
        <div className="swap-in mx-auto max-w-4xl px-4 py-8 sm:px-6">
          <HistoryPage onOpen={openGeneration} />
        </div>
      ) : (
      <div className="swap-in grid grid-cols-[minmax(0,1fr)] gap-8 px-4 py-8 sm:px-6 lg:grid-cols-[13rem_minmax(0,1fr)_22rem] xl:gap-10 xl:px-10 2xl:grid-cols-[15rem_minmax(0,1fr)_26rem]">
        <nav data-tour="steps" className="relative space-y-1 lg:sticky lg:top-24 lg:self-start" aria-label="Steps">
          {/* The selected step's highlight glides between rows (each row is 40px, 4px apart). */}
          <span aria-hidden className="indicator pointer-events-none absolute inset-x-0 top-0 h-10 rounded-xl bg-surface surface-raised" style={{ translate: `0 ${step * 44}px` }} />
          {[...STEPS.map((s) => ({ label: s.label, Icon: s.icon })), { label: 'Create', Icon: Github }].map(({ label, Icon }, i) => (
            <button
              key={label}
              type="button"
              data-tour={i === CREATE ? 'create' : undefined}
              onClick={() => go(i)}
              aria-current={i === step ? 'step' : undefined}
              className={`relative flex h-10 w-full items-center gap-2.5 rounded-xl px-3 text-left text-sm font-medium transition ${i === step ? 'text-stone-900' : 'text-stone-500 hover:bg-surface/60'}`}
            >
              <span className={`grid size-6 place-items-center rounded-full text-xs ${i === step ? 'bg-accent-600 text-white' : i < step && !fixes[i] ? 'bg-emerald-500 text-white' : 'bg-stone-200 text-stone-500'}`}>
                {i < step && !fixes[i] ? <Check className="size-3.5" /> : <Icon className="size-3.5" />}
              </span>
              <span className="flex-1">{label}</span>
              {fixes[i] > 0 && (
                <span className="rounded-full bg-amber-100 px-1.5 text-xs font-bold text-amber-800 tabular-nums" title={`${fixes[i]} to fix here`}>
                  {fixes[i]}
                </span>
              )}
            </button>
          ))}
        </nav>

        <main className="min-w-0">
          <div key={step} className="swap-in" data-tour="form">
            {Current ? <Current bp={bp} update={update} /> : <CreateStep bp={bp} config={config} validation={result} language={language} onLanguage={setLanguage} />}
          </div>
          <div className="mt-8 flex justify-between">
            <Button variant="ghost" onClick={() => go(step - 1)} disabled={step === 0}>
              <ArrowLeft className="size-4" /> Back
            </Button>
            {step < CREATE && (
              <Button data-tour="next" onClick={() => go(step + 1)}>
                {step === CREATE - 1 ? 'Review & create' : 'Next'} <ArrowRight className="size-4" />
              </Button>
            )}
          </div>
        </main>

        <aside className="space-y-4 lg:sticky lg:top-24 lg:self-start">
          <Preview bp={bp} validation={result} pending={pending} language={BACKENDS.find((b) => b.key === language)!.framework} onOpenSite={() => go(STEPS.findIndex((st) => st.key === 'site'))} onGo={go} />
        </aside>
      </div>
      )}
      {notice && <MergeToast conflicts={notice.conflicts} onClose={clearNotice} />}
      <ConfirmDialog
        open={confirming !== null}
        title={confirming === 'new' ? 'Start a new backend?' : 'Start over?'}
        confirmLabel={confirming === 'new' ? 'Start new' : 'Start over'}
        onCancel={() => setConfirming(null)}
        onConfirm={() => {
          setConfirming(null)
          startBuilding(true, confirming === 'new' ? preset : undefined)
        }}
      >
        {namedDraft ? (
          <>
            Your draft <b className="font-medium text-stone-900">{bp.program.name}</b> will be cleared on all your devices, and it can’t be
            brought back. Backends you already created stay in your list.
          </>
        ) : (
          'Your choices here will be cleared.'
        )}
      </ConfirmDialog>
      <Tour stops={TOUR} open={touring && view === 'build'} onClose={() => setTouring(false)} />
    </div>
  )
}

/** After a merge with another device's edits: what happened, briefly. */
function MergeToast({ conflicts, onClose }: { conflicts: string[]; onClose: () => void }) {
  useEffect(() => {
    const t = window.setTimeout(onClose, conflicts.length ? 9000 : 5000)
    return () => window.clearTimeout(t)
  }, [conflicts, onClose])
  return (
    <div role="status" className="toast-in glass fixed right-4 bottom-4 z-[90] flex max-w-sm items-start gap-3 rounded-3xl p-4">
      <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-sky-600 text-white">
        <Check className="size-3.5" />
      </span>
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-medium">Merged edits from another device</p>
        {conflicts.length > 0 && (
          <p className="mt-0.5 text-stone-500">
            Changed on both, so this device’s version was kept: {conflicts.slice(0, 3).join(', ')}
            {conflicts.length > 3 ? ` and ${conflicts.length - 3} more` : ''}.
          </p>
        )}
      </div>
      <button type="button" onClick={onClose} aria-label="Dismiss" className="rounded-full p-1 text-stone-400 hover:text-stone-700">
        <X className="size-4" />
      </button>
    </div>
  )
}
