import { BookOpen, Download, FileJson, LayoutTemplate } from 'lucide-react'
import { useState } from 'react'
import { Button, ButtonLink, Card } from '../../components/ui'
import { CopyBox, SectionForm, type Draft } from './form'
import type { SetupData } from './types'

const ENDPOINTS: [string, string, string][] = [
  ['GET', '/api/v1/session', 'Program, rules, shop state, signed-in user, CSRF token. Call it first.'],
  ['GET', '/api/v1/auth/login?next=…', 'Send the browser here to sign in (Hack Club Auth).'],
  ['POST', '/api/v1/auth/logout', 'Sign out.'],
  ['GET', '/api/v1/hackatime/connect?next=…', 'Send the browser here to link Hackatime.'],
  ['GET', '/api/v1/hackatime/projects', 'The user’s Hackatime projects and hours.'],
  ['GET POST', '/api/v1/projects/', 'List or create the user’s projects.'],
  ['PATCH DELETE', '/api/v1/projects/{id}/', 'Edit or delete a draft.'],
  ['PUT', '/api/v1/projects/{id}/hackatime/', 'Pick which Hackatime projects count: {"names": [...]}.'],
  ['POST', '/api/v1/projects/{id}/check/', 'Run the ship rules without shipping.'],
  ['POST', '/api/v1/projects/{id}/ship/', 'Ship it for review.'],
  ['POST DELETE', '/api/v1/projects/{id}/cover/', 'Upload or remove a cover image (multipart).'],
  ['GET', '/api/v1/shop/items/', 'Shop items (public).'],
  ['GET POST', '/api/v1/shop/orders/', 'The user’s orders, or buy: {"item_id", "quantity"}.'],
  ['GET', '/api/v1/ledger/', 'Every currency movement for the user.'],
  ['GET PATCH', '/api/v1/me', 'The user’s profile.'],
]

const SNIPPETS: Record<string, (base: string) => string> = {
  'fetch client': (base) => `// api.ts: a tiny client for your YSWS backend.
const API = '${base}'
let csrf = ''

export async function api(path: string, init: RequestInit = {}) {
  const res = await fetch(API + path, {
    ...init,
    credentials: 'include', // send the session cookie
    headers: {
      'Content-Type': 'application/json',
      ...(init.method && init.method !== 'GET' ? { 'X-CSRFToken': csrf } : {}),
      ...init.headers,
    },
  })
  if (!res.ok) throw await res.json() // {detail, code}
  return res.status === 204 ? null : res.json()
}

// Call once on load: who's signed in, the program's name, rules and a CSRF token.
export async function boot() {
  const session = await api('/api/v1/session')
  csrf = session.csrf_token
  return session // {program, rules, shop_open, user, ...}
}`,
  'sign in': (base) => `// Sign-in is a redirect, not a fetch. Come back to any page of your frontend:
const next = encodeURIComponent(window.location.origin + '/dashboard')
window.location.href = '${base}/api/v1/auth/login?next=' + next

// After it, /api/v1/session returns the user.`,
  'ship a project': () => `const project = await api('/api/v1/projects/', {
  method: 'POST',
  body: JSON.stringify({
    name: 'Pixel Weather',
    description: 'A weather station on an e-ink screen',
    repo_url: 'https://github.com/me/pixel-weather',
    demo_url: 'https://pixel-weather.dev',
  }),
})
await api(\`/api/v1/projects/\${project.id}/hackatime/\`, {
  method: 'PUT',
  body: JSON.stringify({ names: ['pixel-weather'] }),
})
const check = await api(\`/api/v1/projects/\${project.id}/check/\`, { method: 'POST' })
if (check.status === 'pass') {
  await api(\`/api/v1/projects/\${project.id}/ship/\`, { method: 'POST' })
}`,
  'same-origin proxy': (base) => `// Easiest: serve your frontend and the API from one origin, so cookies just work.

// vite.config.ts
export default { server: { proxy: { '/api': '${base}' } } }

// vercel.json
{ "rewrites": [{ "source": "/api/:path*", "destination": "${base}/api/:path*" }] }

// next.config.js
module.exports = { async rewrites() {
  return [{ source: '/api/:path*', destination: '${base}/api/:path*' }]
} }`,
}

export function FrontendSection({ data, draft, setDraft }: { data: SetupData; draft: Draft; setDraft: (d: Draft) => void }) {
  const [tab, setTab] = useState('fetch client')
  const base = data.links.site_url
  return (
    <>
      <div className="mb-6">
        <h2 className="text-2xl font-bold tracking-tight">Your frontend</h2>
        <p className="mt-1 max-w-2xl text-stone-500">
          The backend is done. Build the site you want on top of it: any framework, any design. Tell it where your frontend lives,
          then use the API below.
        </p>
      </div>

      {!data.fields.find((f) => f.key === 'site_url')?.value && !('site_url' in draft) && (
        <Card className="mb-6 flex flex-wrap items-center justify-between gap-4 bg-orange-50 ring-orange-200">
          <p className="text-sm text-stone-700">
            Is <span className="font-mono font-medium">{window.location.origin}</span> this backend’s public address?
          </p>
          <Button size="sm" onClick={() => setDraft({ ...draft, site_url: window.location.origin })}>
            Use it
          </Button>
        </Card>
      )}

      <SectionForm
        data={data}
        section="frontend"
        draft={draft}
        setDraft={setDraft}
        intro={
          <>
            Browsers only send the sign-in cookie to the same site, so host the frontend on the same domain (e.g.{' '}
            <code>my-ysws.dev</code> + <code>api.my-ysws.dev</code>) or proxy <code>/api</code> through it.
          </>
        }
      />

      <div className="mt-6 grid gap-4 md:grid-cols-3">
        <LinkCard icon={<BookOpen className="size-5" />} title="API reference" text="Every endpoint, try it live." href={data.links.api_docs} />
        <LinkCard icon={<FileJson className="size-5" />} title="OpenAPI schema" text="Generate a typed client." href={data.links.openapi} />
        <LinkCard icon={<Download className="size-5" />} title="Export .env" text="This setup as env vars." href="/api/v1/setup/env" />
      </div>

      <Card className="mt-6">
        <h3 className="text-lg font-semibold">Quick start</h3>
        <div className="mt-4 flex flex-wrap gap-1 rounded-xl bg-stone-100 p-1">
          {Object.keys(SNIPPETS).map((name) => (
            <button
              key={name}
              type="button"
              onClick={() => setTab(name)}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium capitalize ${tab === name ? 'bg-white shadow-sm' : 'text-stone-500 hover:text-stone-800'}`}
            >
              {name}
            </button>
          ))}
        </div>
        <Snippet code={SNIPPETS[tab](base)} />
      </Card>

      <Card className="mt-6 p-0">
        <h3 className="px-6 pt-6 text-lg font-semibold">Endpoints you’ll use</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <tbody className="divide-y divide-stone-100">
              {ENDPOINTS.map(([method, path, what]) => (
                <tr key={method + path}>
                  <td className="py-2.5 pr-3 pl-6 align-top font-mono text-xs font-semibold whitespace-nowrap text-orange-700">{method}</td>
                  <td className="py-2.5 pr-3 align-top font-mono text-xs whitespace-nowrap">{path}</td>
                  <td className="py-2.5 pr-6 align-top text-stone-500">{what}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card className="mt-6 flex flex-wrap items-center gap-4 bg-stone-900 text-stone-100 ring-0">
        <LayoutTemplate className="size-8 text-orange-400" />
        <div className="min-w-0 flex-1">
          <p className="font-semibold">Or start from ours</p>
          <p className="text-sm text-stone-400">
            The participant app at /app uses exactly this API. Fork <code>frontend/</code>, restyle it and ship.
          </p>
        </div>
        <ButtonLink href="/app/" variant="secondary">
          Open it
        </ButtonLink>
      </Card>

      <div className="mt-6">
        <CopyBox label="API base URL" value={base} />
      </div>
    </>
  )
}

function LinkCard({ icon, title, text, href }: { icon: React.ReactNode; title: string; text: string; href: string }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="rounded-3xl bg-white p-5 ring-1 ring-stone-200/70 transition hover:ring-2 hover:ring-orange-400">
      <div className="grid size-10 place-items-center rounded-xl bg-orange-50 text-orange-600">{icon}</div>
      <p className="mt-3 font-semibold">{title}</p>
      <p className="text-sm text-stone-500">{text}</p>
    </a>
  )
}

function Snippet({ code }: { code: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="relative mt-4">
      <pre className="overflow-x-auto rounded-2xl bg-stone-900 p-5 text-[13px] leading-relaxed text-stone-100">
        <code>{code}</code>
      </pre>
      <button
        type="button"
        className="absolute top-3 right-3 rounded-lg bg-stone-700 px-2.5 py-1 text-xs font-medium text-stone-200 hover:bg-stone-600"
        onClick={() => {
          navigator.clipboard?.writeText(code)
          setCopied(true)
          setTimeout(() => setCopied(false), 1500)
        }}
      >
        {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  )
}
