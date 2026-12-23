import { AlertTriangle, FileUp, Sparkles } from 'lucide-react'
import { useRef, useState } from 'react'
import { analyzePlatform, ApiError } from './api'
import type { Blueprint, Endpoint, PlatformAnalysis } from './blueprint'
import type { Update } from './steps'
import { Button, Card, inputClass } from './ui'

const MAX = 300_000

function EndpointLine({ e }: { e: Endpoint | null }) {
  if (!e) return <span className="text-stone-400">not found in the docs</span>
  return (
    <span>
      <code className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-xs font-semibold text-accent-700">{e.method}</code>{' '}
      <code className="font-mono text-xs break-all">{e.url}</code>
      {e.purpose && <span className="text-stone-500"> · {e.purpose}</span>}
    </span>
  )
}

function Result({ a }: { a: PlatformAnalysis }) {
  return (
    <div className="mt-5 space-y-5 text-sm">
      <div>
        <p className="text-lg font-semibold">{a.platform_name}</p>
        <p className="text-stone-600">{a.summary}</p>
      </div>
      <Section title="Authentication"><p>{a.auth}</p></Section>
      <Section title="Send a ship">
        <EndpointLine e={a.submit} />
        {a.submit_fields.length > 0 && (
          <table className="mt-2 w-full text-left text-xs">
            <thead className="text-stone-500"><tr><th className="py-1">Their field</th><th>Filled from</th><th>Required</th></tr></thead>
            <tbody className="divide-y divide-stone-100">
              {a.submit_fields.map((f) => (
                <tr key={f.platform_field}>
                  <td className="py-1.5 pr-3 font-mono break-all">{f.platform_field}</td>
                  <td className={`pr-3 font-mono break-all ${f.source === 'unknown' ? 'text-amber-700' : ''}`}>{f.source}</td>
                  <td>{f.required ? 'yes' : 'no'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
      <Section title={`Decisions come back by ${a.decision_mechanism}`}>
        {a.webhook_events.length > 0 && <p>Events: {a.webhook_events.map((e) => <code key={e} className="mr-2 font-mono text-xs break-all">{e}</code>)}</p>}
        {a.webhook_verification && <p className="mt-1">Verify with: {a.webhook_verification}</p>}
        {a.polling && <p className="mt-1">Polling: <EndpointLine e={a.polling} /></p>}
        {a.hours_field && <p className="mt-1">Approved hours from <code className="font-mono text-xs">{a.hours_field}</code></p>}
        {a.status_mapping.length > 0 && (
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1">{a.status_mapping.map((m) => <span key={m.platform_status} className="whitespace-nowrap"><code className="font-mono text-xs">{m.platform_status}</code> → {m.our_status}</span>)}</div>
        )}
      </Section>
      {a.other_endpoints.length > 0 && (
        <Section title="Other endpoints">
          <ul className="space-y-1">{a.other_endpoints.map((e, i) => <li key={i}><EndpointLine e={e} /></li>)}</ul>
        </Section>
      )}
      {a.env_vars.length > 0 && (
        <Section title="Environment variables to add">
          <ul className="space-y-1">{a.env_vars.map((v) => <li key={v.name}><code className="font-mono text-xs font-semibold">{v.name}</code> <span className="text-stone-500">{v.purpose}</span></li>)}</ul>
        </Section>
      )}
      {a.next_steps.length > 0 && (
        <Section title="Next steps">
          <ol className="list-decimal space-y-1 pl-5">{a.next_steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
        </Section>
      )}
      {a.warnings.length > 0 && (
        <div className="rounded-2xl bg-amber-50 p-4 text-amber-900 ring-1 ring-amber-200">
          <p className="flex items-center gap-2 font-semibold"><AlertTriangle className="size-4" /> Check these in the docs</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">{a.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </div>
      )}
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="mb-1 text-xs font-semibold tracking-wider text-stone-500 uppercase">{title}</p>
      {children}
    </div>
  )
}

/** Paste or upload another review platform's docs; a model (Kimi K3.1 Pro by default) maps them to our backend. */
export function PlatformPanel({ bp, update }: { bp: Blueprint; update: Update }) {
  const [docs, setDocs] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const analysis = bp.reviews.platform

  const run = async () => {
    setBusy(true)
    setError(null)
    try {
      const { analysis } = await analyzePlatform(docs, bp.ship_fields)
      update((d) => void (d.reviews.platform = analysis))
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'The analysis failed. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="mb-6">
      <h3 className="font-semibold">Another review platform</h3>
      <p className="text-sm text-stone-500">
        Paste or upload its API docs as Markdown. An AI model reads them and works out how to send ships, how decisions
        come back, and how its statuses map to yours. The plan goes into your repo as <code>docs/REVIEW_PLATFORM.md</code>; until
        it’s wired in, the backend reviews ships with the pipeline below.
      </p>
      <textarea
        className={`${inputClass} mt-4 h-48 font-mono text-xs`}
        placeholder="# Their API docs, in Markdown…"
        value={docs}
        onChange={(e) => setDocs(e.target.value)}
      />
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <input
          ref={fileInput}
          type="file"
          accept=".md,.markdown,.txt,text/markdown,text/plain"
          className="hidden"
          onChange={async (e) => {
            const f = e.target.files?.[0]
            if (f) setDocs(await f.text())
            e.target.value = ''
          }}
        />
        <Button variant="secondary" onClick={() => fileInput.current?.click()}>
          <FileUp className="size-4" /> Upload .md
        </Button>
        <Button onClick={run} loading={busy} disabled={docs.trim().length < 200 || docs.length > MAX}>
          <Sparkles className="size-4" /> {analysis ? 'Analyze again' : 'Analyze docs'}
        </Button>
        <span className={`text-xs ${docs.length > MAX ? 'text-red-600' : 'text-stone-400'}`}>
          {docs.length.toLocaleString()} / {MAX.toLocaleString()} characters
        </span>
      </div>
      {error && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {analysis && <Result a={analysis} />}
    </Card>
  )
}
