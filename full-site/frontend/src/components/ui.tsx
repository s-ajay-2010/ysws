import { Loader2 } from 'lucide-react'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { Tone } from '../lib/format'

const buttonStyles = {
  primary: 'bg-orange-600 text-white hover:bg-orange-700 shadow-sm shadow-orange-600/20',
  dark: 'bg-stone-900 text-white hover:bg-stone-700',
  secondary: 'bg-white text-stone-800 ring-1 ring-stone-200 hover:bg-stone-50',
  ghost: 'text-stone-600 hover:bg-stone-100',
  danger: 'bg-white text-red-600 ring-1 ring-red-200 hover:bg-red-50',
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof buttonStyles
  loading?: boolean
  size?: 'sm' | 'md' | 'lg'
}

const sizes = { sm: 'px-3 py-1.5 text-sm', md: 'px-4 py-2 text-sm', lg: 'px-6 py-3 text-base' }

export function Button({ variant = 'primary', loading, size = 'md', className = '', children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      className={`inline-flex items-center justify-center gap-2 rounded-full font-medium transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-500 disabled:cursor-not-allowed disabled:opacity-50 ${buttonStyles[variant]} ${sizes[size]} ${className}`}
      disabled={disabled || loading}
      {...rest}
    >
      {loading && <Loader2 className="size-4 animate-spin" />}
      {children}
    </button>
  )
}

export function ButtonLink({
  to,
  href,
  variant = 'primary',
  size = 'md',
  className = '',
  children,
}: {
  to?: string
  href?: string
  variant?: keyof typeof buttonStyles
  size?: 'sm' | 'md' | 'lg'
  className?: string
  children: ReactNode
}) {
  const classes = `inline-flex items-center justify-center gap-2 rounded-full font-medium transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-500 ${buttonStyles[variant]} ${sizes[size]} ${className}`
  return href ? (
    <a className={classes} href={href}>
      {children}
    </a>
  ) : (
    <Link className={classes} to={to ?? '/'}>
      {children}
    </Link>
  )
}

export function Card({ className = '', children }: { className?: string; children: ReactNode }) {
  // A padding class passed in replaces the default instead of fighting it.
  const padding = /(^|\s)p-\d/.test(className) ? '' : 'p-6'
  return <div className={`rounded-3xl bg-white ring-1 ring-stone-200/70 ${padding} ${className}`}>{children}</div>
}

const tones: Record<Tone, string> = {
  stone: 'bg-stone-100 text-stone-700',
  blue: 'bg-sky-100 text-sky-800',
  amber: 'bg-amber-100 text-amber-800',
  green: 'bg-emerald-100 text-emerald-800',
  red: 'bg-red-100 text-red-700',
  orange: 'bg-orange-100 text-orange-800',
}

export function Badge({ tone = 'stone', children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${tones[tone]}`}>
      {children}
    </span>
  )
}

export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-3 py-16 text-stone-400">
      <Loader2 className="size-5 animate-spin" />
      <span>{label}</span>
    </div>
  )
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center rounded-3xl border-2 border-dashed border-stone-200 px-6 py-14 text-center">
      <div className="mb-3 grid size-12 place-items-center rounded-2xl bg-orange-50 text-orange-600">{icon}</div>
      <p className="font-semibold text-stone-800">{title}</p>
      {children && <div className="mt-1 max-w-sm text-sm text-stone-500">{children}</div>}
    </div>
  )
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  const text = error instanceof Error ? error.message : 'Something went wrong.'
  return <p className="rounded-2xl bg-red-50 px-4 py-3 text-sm text-red-700">{text}</p>
}

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-3xl font-bold tracking-tight text-stone-900">{title}</h1>
        {subtitle && <p className="mt-1 text-stone-500">{subtitle}</p>}
      </div>
      {action}
    </div>
  )
}

export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string
  hint?: ReactNode
  error?: string
  children: ReactNode
}) {
  return (
    <label className="block">
      <span className="text-sm font-medium text-stone-800">{label}</span>
      <div className="mt-1.5">{children}</div>
      {error ? (
        <span className="mt-1 block text-sm text-red-600">{error}</span>
      ) : (
        hint && <span className="mt-1 block text-sm text-stone-500">{hint}</span>
      )}
    </label>
  )
}

export const inputClass =
  'w-full rounded-xl border-0 bg-stone-50 px-3.5 py-2.5 text-stone-900 ring-1 ring-stone-200 placeholder:text-stone-400 focus:bg-white focus:ring-2 focus:ring-orange-500 focus:outline-none disabled:opacity-60'

export function Money({ amount, className = '' }: { amount: number; className?: string }) {
  return <span className={`tabular-nums ${className}`}>{amount.toLocaleString()}</span>
}
