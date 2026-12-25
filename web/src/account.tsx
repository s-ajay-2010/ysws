import { ChevronDown, ExternalLink, FileArchive, FileSignature, Compass, FolderGit2, Loader2, LogOut, Monitor, Moon, PencilRuler, RefreshCw, RotateCcw, Shield, Sun, Trash2, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useTheme } from './theme'
import { deleteGeneration, listGenerations, logout, type Account, type Config, type Generation } from './api'
import { Button, Card, ConfirmDialog, GithubMark } from './ui'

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
            <a href={config.nda.sign_url} target="_blank" rel="noreferrer" className="flex items-center justify-center gap-2 rounded-full bg-accent-600 px-5 py-3 text-sm font-semibold text-white hover:bg-accent-700">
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
    <span className={`${size} grid place-items-center rounded-full bg-accent-100 text-sm font-bold text-accent-700`}>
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

function MenuItem({ icon: Icon, onSelect, danger, children }: { icon: LucideIcon; onSelect: () => void; danger?: boolean; children: ReactNode }) {
  return (
    <button
      role="menuitem"
      type="button"
      onClick={onSelect}
      className={`flex w-full items-center gap-2 px-4 py-2 text-left text-sm ${danger ? 'border-t border-stone-100 text-red-600 hover:bg-red-500/10' : 'hover:bg-stone-900/5'}`}
    >
      <Icon className="size-4" /> {children}
    </button>
  )
}

/** The signed-in account: picture button with a dropdown. */
export function AccountMenu({ account, onSignedOut, onHistory, onStartOver, onTour, onAdmin }: { account: Account; onSignedOut: () => void; onHistory: () => void; onStartOver?: () => void; onTour?: () => void; onAdmin?: () => void }) {
  const [open, setOpenRaw] = useState(false)
  const [closing, setClosing] = useState(false)
  // Every entrance has an exit: closing plays the settle animation, then unmounts.
  const setOpen = (next: boolean | ((o: boolean) => boolean)) =>
    setOpenRaw((was) => {
      const value = typeof next === 'function' ? next(was) : next
      if (was && !value) setClosing(true)
      return value
    })
  const ref = useRef<HTMLDivElement>(null)
  // A menu choice closes the menu, then acts.
  const choose = (fn: () => void) => () => {
    setOpen(false)
    fn()
  }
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
        className="flex items-center gap-1 rounded-full p-0.5 ring-2 ring-transparent transition hover:ring-accent-200"
        aria-label="Account menu"
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <Avatar account={account} />
        <ChevronDown className={`size-4 text-stone-400 transition ${open ? 'rotate-180' : ''}`} />
      </button>
      {(open || closing) && (
        <div
          role="menu"
          onAnimationEnd={(e) => e.animationName === 'menu-out' && setClosing(false)}
          className={`glass absolute right-0 z-40 mt-2 w-64 overflow-hidden rounded-3xl py-1 ${open ? 'menu-in' : 'menu-out pointer-events-none'}`}
        >
          <div className="flex items-center gap-3 border-b border-stone-100 px-4 py-3">
            <Avatar account={account} size="size-10" />
            <div className="min-w-0">
              <p className="truncate font-semibold">{account.name || 'You'}</p>
              <p className="truncate text-xs text-stone-500">{account.email || account.slack_id}</p>
            </div>
          </div>
          <MenuItem icon={FolderGit2} onSelect={choose(onHistory)}>My backends</MenuItem>
          {account.is_admin && onAdmin && <MenuItem icon={Shield} onSelect={choose(onAdmin)}>Admin</MenuItem>}
          {onTour && <MenuItem icon={Compass} onSelect={choose(onTour)}>Take the tour</MenuItem>}
          {onStartOver && <MenuItem icon={RotateCcw} onSelect={choose(onStartOver)}>Start over</MenuItem>}
          <div className="flex items-center justify-between px-4 py-2 text-sm">
            <span>Theme</span>
            <ThemeSwitch />
          </div>
          <MenuItem icon={LogOut} danger onSelect={() => logout().then(onSignedOut)}>
            Sign out
          </MenuItem>
        </div>
      )}
    </div>
  )
}

/** A generated backend's kind as a small icon tile. */
export function GenerationIcon({ g, size = 'md' }: { g: Generation; size?: 'sm' | 'md' }) {
  const box = size === 'sm' ? 'size-8 rounded-xl' : 'size-10 rounded-xl'
  const icon = size === 'sm' ? 'size-4' : 'size-5'
  return (
    <span className={`grid shrink-0 place-items-center ${box} ${g.kind === 'github' ? 'bg-stone-900 text-stone-50' : 'bg-stone-100 text-stone-500'}`}>
      {g.kind === 'github' ? <GithubMark className={icon} /> : <FileArchive className={icon} />}
    </span>
  )
}

/** Where a generated backend went: its repository, or the zip's name. */
export const generationLabel = (g: Generation) => (g.kind === 'github' ? g.repo_full_name : `${g.slug}-backend.zip`)

export function HistoryPage({ onOpen }: { onOpen: (id: number) => void }) {
  const [items, setItems] = useState<Generation[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [removing, setRemoving] = useState<Generation | null>(null)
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
                <GenerationIcon g={g} />
                <div className="min-w-0 flex-1">
                  <p className="font-semibold">{g.program_name}</p>
                  <p className="text-sm text-stone-500">
                    {g.kind === 'github' ? (
                      <a href={g.repo_url} target="_blank" rel="noreferrer" className="font-mono text-accent-700 hover:underline">
                        {generationLabel(g)}
                      </a>
                    ) : (
                      <span className="font-mono">{generationLabel(g)}</span>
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
                  onClick={() => setRemoving(g)}
                >
                  <Trash2 className="size-4" />
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <ConfirmDialog
        open={removing !== null}
        title={`Remove ${removing?.program_name ?? ''}?`}
        confirmLabel="Remove"
        onCancel={() => setRemoving(null)}
        onConfirm={() => {
          if (removing) deleteGeneration(removing.id).then(load)
          setRemoving(null)
        }}
      >
        It leaves your list of backends. The repository itself isn’t touched.
      </ConfirmDialog>
    </>
  )
}
