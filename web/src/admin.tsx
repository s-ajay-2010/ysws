// Builder admins (BUILDER_ADMINS on the server): every account, what each one
// built, ban / unban, and a lookup for a running backend's build id.
import { ArrowLeft, ExternalLink, FileJson, Loader2, Search, ShieldBan, ShieldCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { adminAccount, adminAccounts, adminBan, adminBuild, adminGeneration, type AdminAccount, type AdminAccountDetail } from './api'
import { GenerationIcon, generationLabel } from './account'
import { Button, Card, ConfirmDialog, inputClass } from './ui'

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export function AdminPage() {
  const [selected, setSelected] = useState<number | null>(null)
  return selected === null ? <AccountList onOpen={setSelected} /> : <AccountDetail id={selected} onBack={() => setSelected(null)} />
}

function AccountList({ onOpen }: { onOpen: (id: number) => void }) {
  const [q, setQ] = useState('')
  const [items, setItems] = useState<AdminAccount[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    const t = setTimeout(() => {
      adminAccounts(q.trim())
        .then(setItems)
        .catch((e) => setError(e.message))
    }, 250)
    return () => clearTimeout(t)
  }, [q])
  return (
    <>
      <div className="mb-6">
        <h2 className="text-3xl font-bold">Admin</h2>
        <p className="mt-2 text-stone-500">Everyone who has signed in to the builder, and what they built.</p>
      </div>
      <BuildLookup onOpen={onOpen} />
      <label className="relative mt-6 block">
        <span className="sr-only">Search accounts</span>
        <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-stone-400" />
        <input className={`${inputClass} pl-9`} placeholder="Search by name, email, Slack ID or Hack Club Auth id…" value={q} onChange={(e) => setQ(e.target.value)} />
      </label>
      {error && <p className="mt-4 rounded-2xl bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
      {!items ? (
        <Loader2 className="mt-6 size-5 animate-spin text-stone-400" />
      ) : !items.length ? (
        <p className="mt-6 text-sm text-stone-500">No accounts match.</p>
      ) : (
        <ul className="mt-4 divide-y divide-stone-200 overflow-hidden rounded-2xl bg-surface surface-raised">
          {items.map((a) => (
            <li key={a.id}>
              <button type="button" onClick={() => onOpen(a.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-stone-100">
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2">
                    <span className="truncate font-bold">{a.name || 'Unnamed'}</span>
                    {a.is_admin && <span className="rounded-full bg-sky-100 px-2 text-xs text-sky-800">admin</span>}
                    {a.is_banned && <span className="rounded-full bg-red-100 px-2 text-xs text-red-800">banned</span>}
                  </span>
                  <span className="block truncate text-sm text-stone-500">{[a.email, a.slack_id].filter(Boolean).join(', ') || a.hca_sub}</span>
                </span>
                <span className="shrink-0 text-right text-sm">
                  <span className="block font-bold tabular-nums">{a.generations ?? 0} built</span>
                  <span className="block text-xs text-stone-500">last in {when(a.last_login_at)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

/** Paste a backend's build id (its X-Built-With header) to see who made it. */
function BuildLookup({ onOpen }: { onOpen: (id: number) => void }) {
  const [id, setId] = useState('')
  const [result, setResult] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const look = async () => {
    setBusy(true)
    setResult(null)
    try {
      const g = await adminBuild(id.trim())
      setResult(`${g.program_name}, built ${when(g.created_at)} by ${g.account.name || g.account.email}`)
      onOpen(g.account.id)
    } catch (e) {
      setResult((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card>
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          if (id.trim()) void look()
        }}
      >
        <label className="min-w-0 flex-1">
          <span className="text-sm font-bold">Find a backend by build id</span>
          <span className="block text-sm text-stone-500">From its X-Built-With header or /.well-known/ysws-builder.json.</span>
          <input className={`${inputClass} mt-2 font-mono`} placeholder="e.g. 3f9c2a7b1d4e8f60" value={id} onChange={(e) => setId(e.target.value)} spellCheck={false} />
        </label>
        <Button type="submit" variant="secondary" loading={busy} disabled={!id.trim()}>Find</Button>
      </form>
      {result && <p className="mt-3 text-sm text-stone-600">{result}</p>}
    </Card>
  )
}

function AccountDetail({ id, onBack }: { id: number; onBack: () => void }) {
  const [data, setData] = useState<AdminAccountDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [json, setJson] = useState<{ id: number; text: string } | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const load = () => adminAccount(id).then(setData).catch((e) => setError(e.message))
  useEffect(() => {
    load()
  }, [id]) // eslint-disable-line react-hooks/exhaustive-deps

  const showJson = async (genId: number) => {
    if (json?.id === genId) return setJson(null)
    const g = await adminGeneration(genId)
    setJson({ id: genId, text: JSON.stringify({ blueprint: g.blueprint, ysws: g.ysws }, null, 2) })
  }
  const toggleBan = async () => {
    if (!data) return
    setBusy(true)
    try {
      await adminBan(id, !data.account.is_banned, reason)
      setConfirming(false)
      setReason('')
      await load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (error) return <p className="rounded-2xl bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>
  if (!data) return <Loader2 className="size-5 animate-spin text-stone-400" />
  const a = data.account
  return (
    <>
      <button type="button" onClick={onBack} className="mb-4 flex items-center gap-1.5 text-sm text-stone-500 hover:text-stone-900">
        <ArrowLeft className="size-4" /> All accounts
      </button>
      <Card>
        <div className="flex flex-wrap items-start gap-4">
          <div className="min-w-0 flex-1">
            <h2 className="flex items-center gap-2 text-2xl font-bold">
              {a.name || 'Unnamed'}
              {a.is_banned && <span className="rounded-full bg-red-100 px-2 text-sm text-red-800">banned</span>}
            </h2>
            <dl className="mt-3 grid grid-cols-[9rem_minmax(0,1fr)] gap-y-1 text-sm">
              <dt className="text-stone-500">Email</dt><dd className="truncate">{a.email || 'none'}</dd>
              <dt className="text-stone-500">Slack ID</dt><dd>{a.slack_id || 'none'}</dd>
              <dt className="text-stone-500">Hack Club Auth id</dt><dd className="truncate font-mono text-xs leading-5">{a.hca_sub}</dd>
              <dt className="text-stone-500">Verification</dt><dd>{a.verification_status || 'unknown'}</dd>
              <dt className="text-stone-500">First signed in</dt><dd>{when(a.created_at)}</dd>
              <dt className="text-stone-500">Last signed in</dt><dd>{when(a.last_login_at)}</dd>
              {a.is_banned && (<><dt className="text-stone-500">Banned</dt><dd>{a.banned_at && when(a.banned_at)}{a.ban_reason && `: ${a.ban_reason}`}</dd></>)}
              {data.draft && (<><dt className="text-stone-500">Working on</dt><dd>{data.draft.program_name || 'an unnamed draft'}, saved {when(data.draft.updated_at)}</dd></>)}
            </dl>
          </div>
          {!a.is_admin && (
            <Button variant={a.is_banned ? 'secondary' : 'primary'} onClick={() => setConfirming(true)}>
              {a.is_banned ? <ShieldCheck className="size-4" /> : <ShieldBan className="size-4" />} {a.is_banned ? 'Unban' : 'Ban'}
            </Button>
          )}
        </div>
      </Card>

      <h3 className="mt-8 mb-3 text-lg font-bold">Built {data.generations.length} backend{data.generations.length === 1 ? '' : 's'}</h3>
      {!data.generations.length ? (
        <p className="text-sm text-stone-500">Nothing yet.</p>
      ) : (
        <ul className="space-y-2">
          {data.generations.map((g) => (
            <li key={g.id} className="rounded-2xl bg-surface p-3 surface-raised">
              <div className="flex items-center gap-3">
                <GenerationIcon g={g} size="sm" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-bold">{g.program_name}</span>
                  <span className="block truncate text-xs text-stone-500">
                    {generationLabel(g)} · {when(g.created_at)}{g.build_id ? ` · build ${g.build_id}` : ''}
                  </span>
                </span>
                {g.repo_url && (
                  <a href={g.repo_url} target="_blank" rel="noreferrer" className="rounded-full p-2 text-stone-500 hover:bg-stone-100" aria-label="Open the repository">
                    <ExternalLink className="size-4" />
                  </a>
                )}
                <button type="button" onClick={() => void showJson(g.id)} className="rounded-full p-2 text-stone-500 hover:bg-stone-100" aria-label="Show its settings">
                  <FileJson className="size-4" />
                </button>
              </div>
              {json?.id === g.id && <pre className="mt-3 max-h-96 overflow-auto rounded-xl bg-stone-100 p-3 text-[11px] leading-relaxed">{json.text}</pre>}
            </li>
          ))}
        </ul>
      )}

      {data.events.length > 0 && (
        <>
          <h3 className="mt-8 mb-3 text-lg font-bold">Admin history</h3>
          <ul className="space-y-1 text-sm">
            {data.events.map((e, i) => (
              <li key={i} className="text-stone-600">
                {when(e.at)}: {e.action === 'ban' ? 'banned' : 'unbanned'} by {e.by || 'an admin'}{e.detail.reason ? ` (${e.detail.reason})` : ''}
              </li>
            ))}
          </ul>
        </>
      )}

      <ConfirmDialog
        open={confirming}
        title={a.is_banned ? `Unban ${a.name || 'this account'}?` : `Ban ${a.name || 'this account'}?`}
        confirmLabel={a.is_banned ? 'Unban' : 'Ban'}
        onCancel={() => setConfirming(false)}
        onConfirm={() => void toggleBan()}
      >
        {a.is_banned ? (
          'They will be able to sign in and use the builder again.'
        ) : (
          <>
            <span className="block">They are signed out at once and can't sign in again until unbanned. What they already built stays.</span>
            <label className="mt-3 block text-sm">
              <span className="font-bold">Reason (kept in the admin history)</span>
              <input className={`${inputClass} mt-1`} value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} />
            </label>
          </>
        )}
        {busy && <Loader2 className="mt-2 size-4 animate-spin text-stone-400" />}
      </ConfirmDialog>
    </>
  )
}
