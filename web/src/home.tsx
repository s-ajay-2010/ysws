import { ArrowRight, Loader2, Pencil } from 'lucide-react'
import { useEffect, useState } from 'react'
import { listGenerations, type Account, type Generation } from './api'
import { GenerationIcon, generationLabel } from './account'
import { PRESETS, type Preset } from './presets'
import { riseOrder } from './ui'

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
  onNew: (preset: Preset) => void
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
      <h1 className="rise text-4xl font-bold text-balance sm:text-5xl" style={riseOrder(0)}>
        {first ? `Hi ${first}.` : 'Hi.'} What are we shipping?
      </h1>
      <p className="rise mt-3 text-lg text-stone-500" style={riseOrder(1)}>
        Set your program’s rules and get a backend, ready to deploy.
      </p>

      {draftName !== null && (
        <button
          type="button"
          onClick={onContinue}
          className="rise group mt-8 flex w-full items-center gap-4 rounded-2xl bg-surface p-4 text-left surface-raised hover:bg-stone-100"
          style={riseOrder(2)}
        >
          <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-stone-100 text-stone-600">
            <Pencil className="size-4" />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate font-bold">Continue {draftName}</span>
            <span className="block text-sm text-stone-500">Your draft, saved where you left it</span>
          </span>
          <ArrowRight className="size-5 text-stone-400 transition group-hover:translate-x-1" />
        </button>
      )}

      <section className="rise mt-10" style={riseOrder(3)} aria-labelledby="new-heading">
        <h2 id="new-heading" className="text-lg font-bold">Start a new backend</h2>
        <p className="text-sm text-stone-500">Pick the closest fit. You can change every choice in the steps.</p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          {PRESETS.map((preset, i) => (
            <button
              key={preset.key}
              type="button"
              onClick={() => onNew(preset)}
              data-home={i === 0 ? 'new' : undefined}
              className={`group flex flex-col rounded-2xl p-4 text-left transition ${i === 0 ? 'bg-accent-600 text-white hover:bg-accent-700' : 'bg-surface surface-raised hover:bg-stone-100'}`}
            >
              <span className="flex items-center justify-between gap-2 font-bold">
                {preset.name}
                <ArrowRight className={`size-4 transition group-hover:translate-x-1 ${i === 0 ? '' : 'text-stone-400'}`} />
              </span>
              <span className={`mt-1 text-sm ${i === 0 ? 'text-white/80' : 'text-stone-500'}`}>{preset.text}</span>
            </button>
          ))}
        </div>
      </section>

      <div className="rise mt-10" style={riseOrder(4)}>
        <div className="flex items-baseline justify-between">
          <h2 className="text-lg font-bold">Backends you made</h2>
          {items && items.length > 4 && (
            <button type="button" onClick={onAll} className="text-sm text-stone-500 hover:text-stone-900">
              See all {items.length}
            </button>
          )}
        </div>
        {!items ? (
          <Loader2 className="mt-4 size-5 animate-spin text-stone-400" />
        ) : !items.length ? (
          <p className="mt-3 text-sm text-stone-400">None yet. Each one you create lands here, so you can reopen and change it.</p>
        ) : (
          <ul className="mt-2 space-y-1">
            {items.slice(0, 4).map((g) => (
              <li key={g.id}>
                <button
                  type="button"
                  onClick={() => onOpen(g.id)}
                  className="flex w-full items-center gap-3 rounded-2xl px-3 py-2.5 text-left hover:bg-stone-900/5"
                >
                  <GenerationIcon g={g} size="sm" />
                  <span className="min-w-0 flex-1 truncate font-medium">{g.program_name}</span>
                  <span className="hidden truncate font-mono text-xs text-stone-400 sm:block">
                    {generationLabel(g)}
                  </span>
                  <span className="tabular-nums shrink-0 text-xs text-stone-400">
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
