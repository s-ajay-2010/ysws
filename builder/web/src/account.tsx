import { ExternalLink, FileArchive, FileSignature, Loader2, LogOut, PencilRuler, RefreshCw, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { deleteGeneration, devLogin, listGenerations, logout, type Account, type Config, type Generation } from './api'
import { Button, Card, GithubMark } from './ui'

function Centered({ children }: { children: React.ReactNode }) {
  return <div className="grid min-h-screen place-items-center px-4">{children}</div>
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
          <a href="/api/auth/login" className="mt-6 flex w-full items-center justify-center gap-2 rounded-full bg-stone-900 px-5 py-3 text-sm font-semibold text-white hover:bg-stone-700">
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
        <div className="grid size-12 place-items-center rounded-2xl bg-stone-900 text-white">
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

export function AccountMenu({ account, onSignedOut }: { account: Account; onSignedOut: () => void }) {
  return (
    <div className="flex items-center gap-3">
      <span className="hidden text-sm whitespace-nowrap text-stone-600 lg:inline">{account.name || account.email}</span>
      <Button variant="ghost" onClick={() => logout().then(onSignedOut)} aria-label="Sign out">
        <LogOut className="size-4" />
      </Button>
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
                <div className={`grid size-10 place-items-center rounded-xl ${g.kind === 'github' ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-500'}`}>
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
