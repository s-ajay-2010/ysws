import { ChevronDown, ExternalLink, FileArchive, FileSignature, FolderGit2, Loader2, LogOut, Monitor, Moon, PencilRuler, RefreshCw, Sun, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useTheme } from './theme'
import { deleteGeneration, devLogin, listGenerations, logout, type Account, type Config, type Generation } from './api'
import { Button, Card, GithubMark } from './ui'

function Centered({ children }: { children: React.ReactNode }) {
  return (
    <div className="relative grid min-h-screen place-items-center px-4">
      <div className="absolute top-4 right-4">
        <ThemeSwitch />
      </div>
      {children}
    </div>
  )
}

function Logo() {
  return <div className="grid size-12 place-items-center rounded-2xl bg-orange-600 text-lg font-bold text-white">Y</div>
}

export function SignInScreen({ config, onSignedIn }: { config: Config; onSignedIn: () => void }) {
  const failed = new URLSearchParams(window.location.search).get('signin') === 'failed'
  const [busy, setBusy] = useState(false)
  return (
    <Centered>
      <Card className="w-full max-w-md p-8">
        <Logo />
        <h1 className="mt-5 text-3xl font-bold tracking-tight">YSWS Builder</h1>
        <p className="mt-2 text-stone-500">
          Pick how your You Ship, We Ship program works and get a ready-to-deploy backend in your GitHub. Sign in with your
          Hack Club account to start.
        </p>
        {failed && <p className="mt-4 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">That sign-in didn’t work. Try again.</p>}
        {config.signin_enabled ? (
          <a href="/api/auth/login" className="mt-6 flex w-full items-center justify-center gap-2 rounded-full bg-stone-900 px-5 py-3 text-sm font-semibold text-stone-50 hover:bg-stone-700">
            Sign in with Hack Club
          </a>
        ) : (
          <p className="mt-6 rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-900">Hack Club sign-in isn’t set up on this builder yet.</p>
        )}
        {config.dev_login && (
          <Button
            variant="secondary"
            className="mt-3 w-full"
            loading={busy}
            onClick={() => {
              setBusy(true)
              devLogin().then(onSignedIn).finally(() => setBusy(false))
            }}
          >
            Sign in as a dev organizer (local only)
          </Button>
        )}
      </Card>
    </Centered>
  )
}

export function NdaScreen({ config, onRetry }: { config: Config; onRetry: () => void }) {
  const down = config.nda.unavailable
  return (
    <Centered>
      <Card className="w-full max-w-md p-8">
        <div className="grid size-12 place-items-center rounded-2xl bg-stone-900 text-stone-50">
          <FileSignature className="size-6" />
        </div>
        <h1 className="mt-5 text-2xl font-bold tracking-tight">{down ? 'Can’t check your NDA right now' : 'Sign the Hack Club NDA'}</h1>
        <p className="mt-2 text-stone-500">
          {down
            ? 'The NDA service isn’t answering. Try again in a minute.'
            : `The builder is for organizers who have signed the current Hack Club NDA. We couldn’t find a signature for ${config.account?.slack_id || config.account?.email || 'your account'}.`}
        </p>
        <div className="mt-6 flex flex-col gap-2">
          {!down && config.nda.sign_url && (
            <a href={config.nda.sign_url} target="_blank" rel="noreferrer" className="flex items-center justify-center gap-2 rounded-full bg-orange-600 px-5 py-3 text-sm font-semibold text-white hover:bg-orange-700">
              Sign the NDA <ExternalLink className="size-4" />
            </a>
          )}
          <Button variant="secondary" onClick={onRetry}>
            <RefreshCw className="size-4" /> {down ? 'Try again' : 'I’ve signed it, check again'}
          </Button>
          <Button variant="ghost" onClick={() => logout().then(onRetry)}>
            Sign out
          </Button>
        </div>
      </Card>
    </Centered>
  )
}

function Avatar({ account, size = 'size-9' }: { account: Account; size?: string }) {
  const [broken, setBroken] = useState(false)
  const label = account.name || account.email || '?'
  if (account.avatar_url && !broken) {
    return <img src={account.avatar_url} alt="" onError={() => setBroken(true)} className={`${size} rounded-full object-cover ring-2 ring-surface`} />
  }
  return (
    <span className={`${size} grid place-items-center rounded-full bg-orange-100 text-sm font-bold text-orange-700`}>
      {label.slice(0, 1).toUpperCase()}
    </span>
  )
}

/** Light / dark / system switch: a compact segmented control. */
export function ThemeSwitch() {
  const [theme, setTheme] = useTheme()
  const options = [
    { key: 'light' as const, icon: <Sun className="size-4" />, label: 'Light' },
    { key: 'dark' as const, icon: <Moon className="size-4" />, label: 'Dark' },
    { key: 'system' as const, icon: <Monitor className="size-4" />, label: 'System' },
  ]
  return (
    <div className="inline-flex rounded-full bg-stone-100 p-0.5 ring-1 ring-stone-200" role="radiogroup" aria-label="Theme">
      {options.map((o) => (
        <button
          key={o.key}
          type="button"
          role="radio"
          aria-checked={theme === o.key}
          title={o.label}
          aria-label={o.label}
          onClick={() => setTheme(o.key)}
          className={`grid size-7 place-items-center rounded-full transition ${theme === o.key ? 'bg-surface text-stone-900 shadow-sm' : 'text-stone-500 hover:text-stone-800'}`}
        >
          {o.icon}
        </button>
      ))}
    </div>
  )
}

/** The signed-in account: picture button with a dropdown. */
export function AccountMenu({ account, onSignedOut, onHistory }: { account: Account; onSignedOut: () => void; onHistory: () => void }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false)
    const escape = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', escape)
    }
  }, [])
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1 rounded-full p-0.5 ring-2 ring-transparent transition hover:ring-orange-200"
        aria-label="Account menu"
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <Avatar account={account} />
        <ChevronDown className={`size-4 text-stone-400 transition ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-40 mt-2 w-64 overflow-hidden rounded-2xl bg-surface py-1 shadow-xl ring-1 ring-stone-200">
          <div className="flex items-center gap-3 border-b border-stone-100 px-4 py-3">
            <Avatar account={account} size="size-10" />
            <div className="min-w-0">
              <p className="truncate font-semibold">{account.name || 'You'}</p>
              <p className="truncate text-xs text-stone-500">{account.email || account.slack_id}</p>
            </div>
          </div>
          <button
            role="menuitem"
            type="button"
            onClick={() => {
              setOpen(false)
              onHistory()
            }}
            className="flex w-full items-center gap-2 px-4 py-2 text-left text-sm hover:bg-stone-50"
          >
            <FolderGit2 className="size-4" /> My backends
          </button>
          <div className="flex items-center justify-between px-4 py-2 text-sm">
            <span>Theme</span>
            <ThemeSwitch />
          </div>
          <button
            role="menuitem"
            type="button"
            onClick={() => logout().then(onSignedOut)}
            className="flex w-full items-center gap-2 border-t border-stone-100 px-4 py-2 text-left text-sm text-red-600 hover:bg-red-50"
          >
            <LogOut className="size-4" /> Sign out
          </button>
        </div>
      )}
    </div>
  )
}

export function HistoryPage({ onOpen }: { onOpen: (id: number) => void }) {
  const [items, setItems] = useState<Generation[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = () => listGenerations().then((d) => setItems(d.generations)).catch((e) => setError(e.message))
  useEffect(() => {
    load()
  }, [])
  return (
    <>
      <div className="mb-6">
        <h2 className="text-3xl font-bold tracking-tight">My backends</h2>
        <p className="mt-2 text-stone-500">Every backend you’ve generated. Open one to change it and generate a new version.</p>
      </div>
      {error && <p className="rounded-2xl bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
      {!items ? (
        <Loader2 className="size-5 animate-spin text-stone-400" />
      ) : !items.length ? (
        <Card className="text-center text-stone-500">Nothing yet. Your generated backends will show up here.</Card>
      ) : (
        <Card className="p-2">
          <ul className="divide-y divide-stone-100">
            {items.map((g) => (
              <li key={g.id} className="flex flex-wrap items-center gap-4 px-4 py-3.5">
                <div className={`grid size-10 place-items-center rounded-xl ${g.kind === 'github' ? 'bg-stone-900 text-stone-50' : 'bg-stone-100 text-stone-500'}`}>
                  {g.kind === 'github' ? <GithubMark className="size-5" /> : <FileArchive className="size-5" />}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="font-semibold">{g.program_name}</p>
                  <p className="text-sm text-stone-500">
                    {g.kind === 'github' ? (
                      <a href={g.repo_url} target="_blank" rel="noreferrer" className="font-mono text-orange-700 hover:underline">
                        {g.repo_full_name}
                      </a>
                    ) : (
                      <span className="font-mono">{g.slug}-backend.zip</span>
                    )}
                    {' · '}
                    {new Date(g.created_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}
                    {g.review_mode && ` · ${g.review_mode === 'own' ? 'own reviews' : 'Ari'}`}
                  </p>
                </div>
                <Button variant="secondary" onClick={() => onOpen(g.id)}>
                  <PencilRuler className="size-4" /> Open in builder
                </Button>
                <button
                  type="button"
                  className="rounded-full p-2 text-stone-400 hover:bg-red-50 hover:text-red-600"
                  aria-label={`Remove ${g.program_name} from this list`}
                  title="Remove from this list (the repository stays)"
                  onClick={() => window.confirm(`Remove ${g.program_name} from your list? The repository itself isn’t touched.`) && deleteGeneration(g.id).then(load)}
                >
                  <Trash2 className="size-4" />
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  )
}
