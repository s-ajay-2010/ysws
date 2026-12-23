import { ArrowDown, ArrowUp, GripVertical, Plus, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'

/**
 * A list you reorder by dragging (HTML5 drag and drop) or with the arrow
 * buttons (keyboard and touch). Items from a palette can be dropped in too.
 */
export function SortableList<T>({
  items,
  onChange,
  render,
  keyOf,
  onDropNew,
  removable = () => true,
  empty,
}: {
  items: T[]
  onChange: (items: T[]) => void
  render: (item: T, index: number) => ReactNode
  keyOf: (item: T, index: number) => string
  /** A palette item dropped at ``index`` (its id comes from dataTransfer). */
  onDropNew?: (paletteId: string, index: number) => void
  removable?: (item: T) => boolean
  empty?: ReactNode
}) {
  const [dragging, setDragging] = useState<number | null>(null)
  const [over, setOver] = useState<number | null>(null)

  const move = (from: number, to: number) => {
    if (from === to || to < 0 || to >= items.length) return
    const next = [...items]
    const [item] = next.splice(from, 1)
    next.splice(to, 0, item)
    onChange(next)
  }

  const drop = (e: React.DragEvent, index: number) => {
    e.preventDefault()
    const palette = e.dataTransfer.getData('application/x-palette')
    if (palette && onDropNew) onDropNew(palette, index)
    else if (dragging !== null) move(dragging, index > dragging ? index - 1 : index)
    setDragging(null)
    setOver(null)
  }

  const slot = (index: number) => (
    <div
      onDragOver={(e) => {
        e.preventDefault()
        setOver(index)
      }}
      onDragLeave={() => setOver((o) => (o === index ? null : o))}
      onDrop={(e) => drop(e, index)}
      className={`rounded-full transition-all ${over === index ? 'my-1 h-2 bg-accent-500' : 'h-2'}`}
    />
  )

  return (
    <div>
      {items.length === 0 && (
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => drop(e, 0)}
          className="rounded-2xl border-2 border-dashed border-stone-200 p-6 text-center text-sm text-stone-500"
        >
          {empty ?? 'Drag something here'}
        </div>
      )}
      {items.map((item, i) => (
        <div key={keyOf(item, i)}>
          {slot(i)}
          <div
            draggable
            onDragStart={(e) => {
              setDragging(i)
              e.dataTransfer.effectAllowed = 'move'
              e.dataTransfer.setData('text/plain', String(i))
            }}
            onDragEnd={() => {
              setDragging(null)
              setOver(null)
            }}
            className={`flex items-start gap-2 rounded-2xl bg-surface p-3 ring-1 ring-stone-200 transition ${dragging === i ? 'opacity-40' : ''}`}
          >
            <GripVertical className="mt-2 size-4 shrink-0 cursor-grab text-stone-400" aria-hidden />
            <div className="min-w-0 flex-1">{render(item, i)}</div>
            <div className="flex shrink-0 flex-col">
              <button type="button" aria-label="Move up" disabled={i === 0} onClick={() => move(i, i - 1)} className="rounded p-1 text-stone-400 hover:text-stone-800 disabled:opacity-30">
                <ArrowUp className="size-3.5" />
              </button>
              <button type="button" aria-label="Move down" disabled={i === items.length - 1} onClick={() => move(i, i + 1)} className="rounded p-1 text-stone-400 hover:text-stone-800 disabled:opacity-30">
                <ArrowDown className="size-3.5" />
              </button>
            </div>
            {removable(item) && (
              <button type="button" aria-label="Remove" onClick={() => onChange(items.filter((_, j) => j !== i))} className="rounded-full p-1.5 text-stone-400 hover:bg-red-50 hover:text-red-600">
                <X className="size-4" />
              </button>
            )}
          </div>
        </div>
      ))}
      {items.length > 0 && slot(items.length)}
    </div>
  )
}

/** Things to drag into a SortableList (or click to add at the end). */
export function Palette({ items, onAdd }: { items: { id: string; label: string; hint?: string; disabled?: boolean }[]; onAdd: (id: string) => void }) {
  return (
    <div className="flex flex-wrap gap-2">
      {items.map((p) => (
        <button
          key={p.id}
          type="button"
          draggable={!p.disabled}
          disabled={p.disabled}
          title={p.hint ? `${p.hint} Drag into the list, or click to add.` : 'Drag into the list, or click to add.'}
          onDragStart={(e) => {
            e.dataTransfer.effectAllowed = 'copy'
            e.dataTransfer.setData('application/x-palette', p.id)
          }}
          onClick={() => onAdd(p.id)}
          className="inline-flex cursor-grab items-center gap-1.5 rounded-full bg-surface px-3 py-1.5 text-sm font-medium ring-1 ring-stone-200 transition hover:ring-accent-400 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Plus className="size-3.5 text-accent-600" /> {p.label}
        </button>
      ))}
    </div>
  )
}
