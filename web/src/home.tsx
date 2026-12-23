import { ArrowRight, FileArchive, Loader2, Pencil, Plus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { listGenerations, type Account, type Generation } from './api'
import { GithubMark } from './ui'

/**
 * What a signed-in organizer sees first: one thing to do (make a backend),
 * the draft they left, and what they made before. Nothing else.
 */
export function Home({
  account,
  draftName,
  onNew,
  onContinue,
  onOpen,
  onAll,
}: {
  account: Account
  draftName: string | null
  onNew: () => void
  onContinue: () => void
  onOpen: (id: number) => void
  onAll: () => void
}) {
  const [items, setItems] = useState<Generation[] | null>(null)
  useEffect(() => {
    listGenerations()
      .then((d) => setItems(d.generations))
      .catch(() => setItems([]))
  }, [])
  const first = (account.name || '').split(' ')[0]

  return (
    <div className="swap-in mx-auto flex min-h-[calc(100vh-4rem)] w-full max-w-3xl flex-col justify-center px-6 py-12">
      <h1 className="rise text-4xl font-semibold tracking-tight sm:text-5xl" style={{ '--i': 0 } as React.CSSProperties}>
        {first ? `Hi ${first}.` : 'Hi.'} What are we shipping?
      </h1>
      <p className="rise mt-3 text-lg text-stone-500" style={{ '--i': 1 } as React.CSSProperties}>
        Pick your rules and get a YSWS backend, ready to deploy.
      </p>

      <div className="rise mt-10 grid gap-3 sm:grid-cols-2" style={{ '--i': 2 } as React.CSSProperties}>
        <button
          type="button"
          onClick={onNew}
          data-home="new"
          className="group flex items-center gap-4 rounded-3xl bg-orange-600 p-5 text-left text-white"
        >
          <span className="grid size-12 shrink-0 place-items-center rounded-2xl bg-white/15">
            <Plus className="size-6" />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-lg font-semibold">New backend</span>
            <span className="block text-sm text-white/75">Takes a few minutes</span>
          </span>
          <ArrowRight className="size-5 transition group-hover:translate-x-1" />
        </button>
        {draftName !== null && (
          <button
            type="button"
            onClick={onContinue}
            className="group flex items-center gap-4 rounded-3xl bg-surface p-5 text-left surface-raised hover:bg-stone-100"
          >
            <span className="grid size-12 shrink-0 place-items-center rounded-2xl bg-stone-100 text-stone-600">
              <Pencil className="size-5" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-lg font-semibold">{draftName || 'Your draft'}</span>
              <span className="block text-sm text-stone-500">Continue where you left off</span>
            </span>
            <ArrowRight className="size-5 text-stone-400 transition group-hover:translate-x-1" />
          </button>
        )}
      </div>

      <div className="rise mt-12" style={{ '--i': 3 } as React.CSSProperties}>
        <div className="flex items-baseline justify-between">
          <h2 className="text-sm font-medium text-stone-500">Your backends</h2>
          {items && items.length > 4 && (
            <button type="button" onClick={onAll} className="text-sm text-stone-500 hover:text-stone-900">
              See all {items.length}
            </button>
          )}
        </div>
        {!items ? (
          <Loader2 className="mt-4 size-5 animate-spin text-stone-400" />
        ) : !items.length ? (
          <p className="mt-3 text-sm text-stone-400">None yet. They’ll show up here.</p>
        ) : (
          <ul className="mt-2 space-y-1">
            {items.slice(0, 4).map((g) => (
              <li key={g.id}>
                <button
                  type="button"
                  onClick={() => onOpen(g.id)}
                  className="flex w-full items-center gap-3 rounded-2xl px-3 py-2.5 text-left hover:bg-stone-900/5"
                >
                  <span className="grid size-8 shrink-0 place-items-center rounded-xl bg-stone-100 text-stone-500">
                    {g.kind === 'github' ? <GithubMark className="size-4" /> : <FileArchive className="size-4" />}
                  </span>
                  <span className="min-w-0 flex-1 truncate font-medium">{g.program_name}</span>
                  <span className="hidden truncate font-mono text-xs text-stone-400 sm:block">
                    {g.kind === 'github' ? g.repo_full_name : `${g.slug}-backend.zip`}
                  </span>
                  <span className="tabular shrink-0 text-xs text-stone-400">
                    {new Date(g.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
