import { Loader2, X } from 'lucide-react'
import { useEffect, useRef, useState, type ButtonHTMLAttributes, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

export const inputClass =
  'w-full rounded-xl border-0 bg-stone-50 px-3.5 py-2.5 text-stone-900 ring-1 ring-stone-200 placeholder:text-stone-400 focus:bg-surface focus:ring-2 focus:ring-accent-500 focus:outline-none'

const variants = {
  primary: 'bg-accent-600 text-white hover:bg-accent-700',
  dark: 'bg-stone-900 text-stone-50 hover:bg-stone-700',
  secondary: 'bg-surface text-stone-800 ring-1 ring-stone-200 hover:bg-stone-50',
  ghost: 'text-stone-600 hover:bg-stone-100',
}

export function Button({
  variant = 'primary',
  loading,
  className = '',
  children,
  disabled,
  ref,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof variants; loading?: boolean; ref?: React.Ref<HTMLButtonElement> }) {
  return (
    <button
      ref={ref}
      type="button"
      className={`inline-flex items-center justify-center gap-2 rounded-full px-4 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${variants[variant]} ${className}`}
      disabled={disabled || loading}
      {...rest}
    >
      {loading && <Loader2 className="size-4 animate-spin" />}
      {children}
    </button>
  )
}

export function Card({ className = '', children }: { className?: string; children: ReactNode }) {
  return <div className={`@container rounded-3xl bg-surface p-6 surface-raised ${className}`}>{children}</div>
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="text-sm font-medium text-stone-800">{label}</span>
      <div className="mt-1.5">{children}</div>
      {hint && <span className="mt-1 block text-sm text-stone-500">{hint}</span>}
    </label>
  )
}

export function Text({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder?: string }) {
  return <input className={inputClass} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
}

export function NumberInput({
  value,
  onChange,
  step = 1,
  min,
  max,
  suffix,
  allowEmpty,
}: {
  value: number | null
  onChange: (v: number | null) => void
  step?: number
  min?: number
  max?: number
  suffix?: string
  allowEmpty?: boolean
}) {
  return (
    <div className="relative">
      <input
        type="number"
        className={`${inputClass} ${suffix ? 'pr-12' : ''}`}
        value={value ?? ''}
        step={step}
        min={min}
        max={max}
        onChange={(e) => onChange(e.target.value === '' ? (allowEmpty ? null : 0) : Number(e.target.value))}
      />
      {suffix && <span className="pointer-events-none absolute top-1/2 right-3.5 -translate-y-1/2 text-sm text-stone-400">{suffix}</span>}
    </div>
  )
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 shrink-0 rounded-full transition ${checked ? 'bg-accent-600' : 'bg-stone-300'}`}
    >
      <span className={`absolute top-0.5 left-0.5 size-5 rounded-full bg-surface shadow transition ${checked ? 'translate-x-5' : ''}`} />
    </button>
  )
}

/** A feature that can be switched on, with its settings shown when it is. */
export function FeatureCard({
  icon,
  title,
  text,
  on,
  onToggle,
  children,
}: {
  icon: ReactNode
  title: string
  text: ReactNode
  on: boolean
  onToggle: (v: boolean) => void
  children?: ReactNode
}) {
  return (
    <div className={`@container rounded-2xl p-5 ring-1 transition ${on ? 'bg-accent-50/60 ring-accent-200' : 'bg-surface ring-stone-200'}`}>
      <div className="flex items-start gap-4">
        <div className={`grid size-10 shrink-0 place-items-center rounded-xl ${on ? 'bg-accent-600 text-white' : 'bg-stone-100 text-stone-500'}`}>{icon}</div>
        <div className="min-w-0 flex-1">
          <p className="font-semibold">{title}</p>
          <p className="text-sm text-stone-500">{text}</p>
        </div>
        <Toggle checked={on} onChange={onToggle} label={title} />
      </div>
      {on && children && <div className="pop-in mt-4 grid gap-4 border-t border-accent-100 pt-4 @lg:grid-cols-3">{children}</div>}
    </div>
  )
}

export function Tags({ value, onChange, placeholder }: { value: string[]; onChange: (v: string[]) => void; placeholder: string }) {
  const [text, setText] = useState('')
  const add = (raw: string) => {
    const parts = raw.split(',').map((s) => s.trim()).filter(Boolean)
    if (parts.length) onChange([...value, ...parts.filter((p) => !value.includes(p))])
    setText('')
  }
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault()
      add(text)
    } else if (e.key === 'Backspace' && !text && value.length) onChange(value.slice(0, -1))
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5 rounded-xl bg-stone-50 px-2 py-2 ring-1 ring-stone-200 focus-within:bg-surface focus-within:ring-2 focus-within:ring-accent-500">
      {value.map((tag) => (
        <span key={tag} className="flex items-center gap-1 rounded-lg bg-surface px-2 py-0.5 text-sm ring-1 ring-stone-200">
          {tag}
          <button type="button" aria-label={`Remove ${tag}`} onClick={() => onChange(value.filter((t) => t !== tag))}>
            <X className="size-3 text-stone-400 hover:text-stone-700" />
          </button>
        </span>
      ))}
      <input
        className="min-w-28 flex-1 bg-transparent px-1.5 py-0.5 outline-none placeholder:text-stone-400"
        value={text}
        placeholder={value.length ? '' : placeholder}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKey}
        onBlur={() => text && add(text)}
      />
    </div>
  )
}

export function StepHeader({ step, title, children }: { step: number; title: string; children: ReactNode }) {
  return (
    <div className="mb-6">
      <p className="text-sm font-semibold text-accent-600">Step {step}</p>
      <h2 className="mt-1 text-3xl font-semibold tracking-tight">{title}</h2>
      <p className="mt-2 max-w-2xl text-stone-500">{children}</p>
    </div>
  )
}

/** GitHub's mark (lucide no longer ships brand icons). */
export function GithubMark({ className = 'size-4' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
    </svg>
  )
}

/** A length of time stored in minutes, entered in minutes or hours. */
export function DurationInput({ minutes, onChange, min = 0 }: { minutes: number; onChange: (minutes: number) => void; min?: number }) {
  const [unit, setUnit] = useState<'min' | 'h'>(minutes >= 60 && minutes % 60 === 0 ? 'h' : 'min')
  const shown = unit === 'h' ? minutes / 60 : minutes
  return (
    <div className="flex gap-2">
      <input
        type="number"
        className={`${inputClass} min-w-0 flex-1`}
        min={unit === 'h' ? Math.max(min / 60, 0) : min}
        step={unit === 'h' ? 0.25 : 5}
        value={Number.isFinite(shown) ? shown : ''}
        onChange={(e) => onChange(Math.round((Number(e.target.value) || 0) * (unit === 'h' ? 60 : 1)))}
      />
      <select className={`${inputClass.replace('w-full', 'w-28')} shrink-0`} value={unit} onChange={(e) => setUnit(e.target.value as 'min' | 'h')} aria-label="Unit">
        <option value="min">min</option>
        <option value="h">hours</option>
      </select>
    </div>
  )
}

/**
 * A small confirm dialog, in place of the browser's: the page dims, the card
 * pops in, Esc or a click outside cancels, and focus starts on Cancel so
 * Enter never destroys anything by accident.
 */
export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  onConfirm,
  onCancel,
}: {
  open: boolean
  title: string
  children: ReactNode
  confirmLabel: string
  onConfirm: () => void
  onCancel: () => void
}) {
  const cancel = useRef<HTMLButtonElement>(null)
  // The latest onCancel, so a re-render (typing in a field inside the dialog)
  // doesn't re-run the effect and pull focus back to Cancel.
  const onCancelRef = useRef(onCancel)
  onCancelRef.current = onCancel
  useEffect(() => {
    if (!open) return
    cancel.current?.focus()
    const onKey = (e: globalThis.KeyboardEvent) => e.key === 'Escape' && onCancelRef.current()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])
  if (!open) return null
  return createPortal(
    <div className="fixed inset-0 z-[110] grid place-items-center p-4" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
      <div className="dialog-backdrop absolute inset-0 bg-stone-950/40 dark:bg-black/50" onClick={onCancel} />
      <div className="pop-in glass relative w-full max-w-sm rounded-3xl p-6">
        <h2 id="confirm-title" className="text-lg font-semibold tracking-tight">
          {title}
        </h2>
        <div className="mt-2 text-sm text-stone-600">{children}</div>
        <div className="mt-6 flex justify-end gap-2">
          <Button ref={cancel} variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          <Button onClick={onConfirm}>{confirmLabel}</Button>
        </div>
      </div>
    </div>,
    document.body,
  )
}

/** Stagger order for an arrival animation (`.rise` reads --i). */
export function riseOrder(i: number): CSSProperties {
  return { '--i': i } as CSSProperties
}
