import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, KeyRound, RotateCcw, X } from 'lucide-react'
import { useState, type KeyboardEvent, type ReactNode } from 'react'
import { api, ApiError } from '../../lib/api'
import { useToast } from '../../components/Toast'
import { Badge, Button, Card, ErrorNote, inputClass } from '../../components/ui'
import type { FieldValue, SetupData, SetupField } from './types'

export type Draft = Record<string, FieldValue | undefined>

/** Save `{key: value|null}`; refreshes the setup data and the app's session. */
export function useSaveSetup() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { values?: Record<string, FieldValue>; shop_open?: boolean }) =>
      api<SetupData>('setup', { method: 'PATCH', json: { values: {}, ...body } }),
    onSuccess: (data) => {
      client.setQueryData(['setup'], data)
      client.invalidateQueries({ queryKey: ['session'] })
    },
  })
}

export function fieldErrors(error: unknown): Record<string, string> {
  if (error instanceof ApiError && error.body.errors && typeof error.body.errors === 'object') {
    return error.body.errors as Record<string, string>
  }
  return {}
}

export function CopyBox({ label, value, hint }: { label: string; value: string; hint?: ReactNode }) {
  const [copied, setCopied] = useState(false)
  return (
    <div>
      <p className="text-sm font-medium text-stone-800">{label}</p>
      <div className="mt-1.5 flex items-center gap-2 rounded-xl bg-stone-900 py-1.5 pr-1.5 pl-3.5 font-mono text-sm text-stone-100">
        <span className="min-w-0 flex-1 truncate" title={value}>
          {value}
        </span>
        <button
          type="button"
          className="flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-sans font-medium text-stone-300 hover:bg-stone-700 hover:text-white"
          onClick={() => {
            navigator.clipboard?.writeText(value)
            setCopied(true)
            setTimeout(() => setCopied(false), 1500)
          }}
        >
          {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      {hint && <p className="mt-1 text-sm text-stone-500">{hint}</p>}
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
      className={`relative h-6 w-11 shrink-0 rounded-full transition ${checked ? 'bg-orange-600' : 'bg-stone-300'}`}
    >
      <span className={`absolute top-0.5 left-0.5 size-5 rounded-full bg-white shadow transition ${checked ? 'translate-x-5' : ''}`} />
    </button>
  )
}

function TagInput({ value, onChange, placeholder }: { value: string[]; onChange: (v: string[]) => void; placeholder: string }) {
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
    } else if (e.key === 'Backspace' && !text && value.length) {
      onChange(value.slice(0, -1))
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5 rounded-xl bg-stone-50 px-2 py-2 ring-1 ring-stone-200 focus-within:bg-white focus-within:ring-2 focus-within:ring-orange-500">
      {value.map((tag) => (
        <span key={tag} className="flex items-center gap-1 rounded-lg bg-white px-2 py-0.5 text-sm ring-1 ring-stone-200">
          {tag}
          <button type="button" aria-label={`Remove ${tag}`} onClick={() => onChange(value.filter((t) => t !== tag))}>
            <X className="size-3 text-stone-400 hover:text-stone-700" />
          </button>
        </span>
      ))}
      <input
        className="min-w-32 flex-1 bg-transparent px-1.5 py-0.5 outline-none placeholder:text-stone-400"
        value={text}
        placeholder={value.length ? '' : placeholder}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKey}
        onBlur={() => text && add(text)}
      />
    </div>
  )
}

const placeholders: Record<string, string> = {
  name: 'Hardware Hack',
  slug: 'hardware-hack',
  tagline: 'Build a gadget, we ship you parts.',
  track: 'software',
  contact_email: 'team@my-ysws.dev',
  slack_channel: '#my-ysws',
  currency_name: 'Bolts',
  currency_symbol: 'BLT',
  lang_required: 'Java, Kotlin',
  lang_capped: 'HTML, CSS',
  source_extensions: '.java, .kt',
  site_url: 'https://api.my-ysws.dev',
  frontend_url: 'https://my-ysws.dev/dashboard',
  frontend_origins: 'https://my-ysws.dev',
}

function FieldInput({ field, value, onChange }: { field: SetupField; value: FieldValue; onChange: (v: FieldValue) => void }) {
  const ph = placeholders[field.key] ?? ''
  switch (field.kind) {
    case 'bool':
      return <Toggle checked={Boolean(value)} onChange={onChange} label={field.label} />
    case 'choice':
      return (
        <div className="inline-flex rounded-xl bg-stone-100 p-1">
          {field.choices.map((choice) => (
            <button
              key={choice}
              type="button"
              onClick={() => onChange(choice)}
              className={`rounded-lg px-4 py-1.5 text-sm font-medium capitalize transition ${value === choice ? 'bg-white shadow-sm' : 'text-stone-500 hover:text-stone-800'}`}
            >
              {choice}
            </button>
          ))}
        </div>
      )
    case 'list':
    case 'ext_list':
    case 'origin_list':
      return <TagInput value={(value as string[] | null) ?? []} onChange={onChange} placeholder={ph} />
    case 'ratio':
      return (
        <div className="flex items-center gap-3">
          <input
            type="range"
            min={0}
            max={100}
            step={5}
            className="flex-1 accent-orange-600"
            value={Math.round(((value as number | null) ?? 0) * 100)}
            onChange={(e) => onChange(Number(e.target.value) / 100)}
          />
          <span className="w-12 text-right font-medium tabular-nums">{Math.round(((value as number | null) ?? 0) * 100)}%</span>
        </div>
      )
    case 'int':
    case 'float':
      return (
        <input
          type="number"
          className={inputClass}
          min={0}
          step={field.kind === 'int' ? 1 : 0.5}
          value={value === null || value === undefined ? '' : String(value)}
          onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))}
        />
      )
    case 'date':
      return (
        <input
          type="date"
          className={inputClass}
          value={(value as string | null) ?? ''}
          onChange={(e) => onChange(e.target.value || null)}
        />
      )
    default:
      return (
        <input
          className={inputClass}
          type={field.kind === 'email' ? 'email' : field.kind === 'url' ? 'url' : 'text'}
          placeholder={ph}
          value={(value as string | null) ?? ''}
          onChange={(e) => onChange(e.target.value)}
        />
      )
  }
}

function SecretInput({ field, draft, onChange }: { field: SetupField; draft: FieldValue | undefined; onChange: (v: FieldValue | undefined) => void }) {
  const clearing = draft === null
  return (
    <div className="flex items-center gap-2">
      <div className="relative flex-1">
        <KeyRound className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-stone-400" />
        <input
          type="password"
          autoComplete="off"
          className={`${inputClass} pl-9`}
          placeholder={clearing ? 'Will be removed when you save' : field.is_set ? '•••••••• saved — type to replace' : 'Paste it here'}
          value={typeof draft === 'string' ? draft : ''}
          onChange={(e) => onChange(e.target.value || undefined)}
        />
      </div>
      {field.is_set && field.source === 'setup' && !clearing && (
        <Button type="button" variant="ghost" size="sm" onClick={() => onChange(null)}>
          Remove
        </Button>
      )}
      {clearing && (
        <Button type="button" variant="ghost" size="sm" onClick={() => onChange(undefined)}>
          Keep
        </Button>
      )}
    </div>
  )
}

export function FieldRow({
  field,
  draft,
  setDraft,
  error,
}: {
  field: SetupField
  draft: Draft
  setDraft: (d: Draft) => void
  error?: string
}) {
  const edited = field.key in draft
  const value = edited ? (draft[field.key] as FieldValue) : field.value
  const set = (v: FieldValue | undefined) => {
    const next = { ...draft }
    if (v === undefined) delete next[field.key]
    else next[field.key] = v
    setDraft(next)
  }
  const inline = field.kind === 'bool'
  return (
    <div className={inline ? 'flex items-start justify-between gap-6' : ''}>
      <div className={inline ? '' : 'mb-1.5'}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium text-stone-800">{field.label}</span>
          {field.secret ? (
            field.is_set ? <Badge tone="green">Saved</Badge> : <Badge tone="amber">Not set</Badge>
          ) : field.source === 'setup' ? (
            <Badge tone="orange">Custom</Badge>
          ) : null}
          {field.source === 'setup' && !field.secret && !edited && (
            <button
              type="button"
              className="flex items-center gap-1 text-xs text-stone-400 hover:text-stone-700"
              onClick={() => set(null)}
              title={field.env ? `Go back to the server default (${field.env})` : 'Clear'}
            >
              <RotateCcw className="size-3" /> Reset
            </button>
          )}
          {edited && draft[field.key] === null && !field.secret && <Badge tone="stone">Resets on save</Badge>}
        </div>
        {inline && field.help && <p className="mt-0.5 text-sm text-stone-500">{field.help}</p>}
      </div>
      {field.secret ? (
        <SecretInput field={field} draft={draft[field.key]} onChange={set} />
      ) : (
        <FieldInput field={field} value={value} onChange={set} />
      )}
      {error ? (
        <p className="mt-1 text-sm text-red-600">{error}</p>
      ) : (
        !inline && field.help && <p className="mt-1 text-sm text-stone-500">{field.help}</p>
      )}
    </div>
  )
}

/** One section's fields with a sticky save bar. `children` render around the form. */
export function SectionForm({
  data,
  section,
  keys,
  draft,
  setDraft,
  title,
  intro,
  aside,
}: {
  data: SetupData
  section: string
  keys?: string[]
  draft: Draft
  setDraft: (d: Draft) => void
  title?: string
  intro?: ReactNode
  aside?: ReactNode
}) {
  const toast = useToast()
  const save = useSaveSetup()
  const fields = data.fields.filter((f) => f.section === section && (!keys || keys.includes(f.key)))
  const errors = fieldErrors(save.error)
  const pending = Object.keys(draft).filter((k) => fields.some((f) => f.key === k))
  const submit = () => {
    const values: Record<string, FieldValue> = {}
    for (const key of pending) values[key] = draft[key] as FieldValue
    save.mutate(
      { values },
      {
        onSuccess: () => {
          const rest = { ...draft }
          for (const key of pending) delete rest[key]
          setDraft(rest)
          toast('Saved. It’s live now.')
        },
      },
    )
  }
  return (
    <Card>
      {title && <h3 className="text-lg font-semibold">{title}</h3>}
      {intro && <div className="mt-1 text-sm text-stone-500">{intro}</div>}
      <div className={`grid gap-6 ${title || intro ? 'mt-6' : ''} ${aside ? 'lg:grid-cols-[1fr_18rem]' : ''}`}>
        <div className="space-y-5">
          {fields.map((field) => (
            <FieldRow key={field.key} field={field} draft={draft} setDraft={setDraft} error={errors[field.key]} />
          ))}
        </div>
        {aside && <div>{aside}</div>}
      </div>
      {save.isError && !Object.keys(errors).length && <div className="mt-4"><ErrorNote error={save.error} /></div>}
      <div className="mt-6 flex items-center justify-end gap-3 border-t border-stone-100 pt-4">
        {pending.length > 0 && (
          <>
            <span className="text-sm text-stone-500">{pending.length} unsaved change{pending.length > 1 ? 's' : ''}</span>
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                const rest = { ...draft }
                for (const key of pending) delete rest[key]
                setDraft(rest)
                save.reset()
              }}
            >
              Discard
            </Button>
          </>
        )}
        <Button type="button" onClick={submit} loading={save.isPending} disabled={!pending.length}>
          Save
        </Button>
      </div>
    </Card>
  )
}

/** The value a field will have after saving: the draft if edited, else the server's. */
export function effective(data: SetupData, draft: Draft, key: string): FieldValue {
  if (key in draft) {
    const v = draft[key]
    if (v !== null && v !== undefined) return v
  }
  return data.fields.find((f) => f.key === key)?.value ?? null
}
