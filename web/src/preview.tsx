import { Eye, LogIn, LogOut, Maximize2, Monitor, Smartphone } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { starterPreview } from './api'
import type { Blueprint } from './blueprint'

type Assets = { html: string; css: string; js: string }
let assetsPromise: Promise<Assets> | null = null
const loadAssets = () => (assetsPromise ??= starterPreview())

/** Sample API answers for the preview, shaped like the generated backend's. */
function sampleData(bp: Blueprint, signedIn: boolean) {
  const symbol = bp.currency.symbol || 'TK'
  const extra = Object.fromEntries(
    bp.ship_fields.map((f) => [f.key, f.type === 'checkbox' ? true : f.type === 'number' ? 2 : f.type === 'select' ? f.options[0] ?? '' : f.type === 'url' ? 'https://example.com/demo' : 'Sample answer']),
  )
  const project = (id: number, name: string, state: string, hours: number) => ({
    id, name, state, description: 'A small sample project.', repo_url: 'https://github.com/you/' + name.toLowerCase().replace(/ /g, '-'),
    demo_url: '', extra, hackatime_projects: [name.toLowerCase().replace(/ /g, '-')], total_seconds: hours * 3600,
    check_reasons: [], reviewer_notes: state === 'needs_checkpoint' ? 'Add a README with screenshots, then ship again.' : '',
  })
  return {
    session: {
      program: {
        name: bp.program.name || 'Your program', slug: bp.program.slug, tagline: bp.program.tagline,
        currency_name: bp.currency.name, currency_symbol: symbol, track: bp.program.track,
        contact_email: bp.program.contact_email, slack_channel: bp.program.slack_channel,
      },
      rules: { ...bp.rules, currency_per_hour: bp.currency.per_hour, max_hours_per_project: bp.currency.max_hours, require_verification: bp.signin.require_verification, ship_fields: bp.ship_fields },
      shop_open: bp.modules.shop,
      allow_signups: true,
      user: signedIn ? { display_name: 'Ada Lovelace', balance: 240, hackatime_connected: true } : null,
      messages: [],
      csrf_token: 'preview',
    },
    projects: [project(1, 'Pixel Racer', 'in_review', 7.5), project(2, 'Weather Bot', 'draft', 3.2), project(3, 'Tiny Synth', 'needs_checkpoint', 5)],
    hackatime: [{ name: 'pixel-racer', total_seconds: 27000 }, { name: 'weather-bot', total_seconds: 11520 }],
    shop: [
      { id: 1, name: 'Sticker pack', description: 'Holographic stickers', price: 20, stock: 50, image: null },
      { id: 2, name: 'Hoodie', description: 'Soft, with your program’s logo', price: 120, stock: 10, image: null },
      { id: 3, name: 'Mechanical keyboard', description: 'For your next project', price: 400, stock: 3, image: null },
    ],
    ledger: [
      { reason: 'Approved ship: Pixel Racer', kind: 'ship', amount: 260, created_at: '2026-12-01T10:00:00Z' },
      { reason: 'Sticker pack', kind: 'purchase', amount: -20, created_at: '2026-12-02T10:00:00Z' },
    ],
  }
}

// Runs inside the sandboxed iframe, before the starter site's app.js.
const MOCK = `(() => {
  const data = JSON.parse(document.getElementById('preview-data').textContent);
  let signedIn = !!data.session.user;
  const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  window.fetch = async (url, opts = {}) => {
    const path = String(url).replace(/^\\/api\\/v1\\//, '').split('?')[0];
    const method = (opts.method || 'GET').toUpperCase();
    if (path === 'session') return json({ ...data.session, user: signedIn ? data.session.user : null });
    if (path === 'auth/logout') { parent.postMessage({ type: 'ysws-preview-auth', signedIn: false }, '*'); return json({}); }
    if (path === 'projects/' && method === 'POST') return json({ ...data.projects[1], id: 2 }, 201);
    if (path === 'projects/') return json({ results: data.projects });
    const m = path.match(/^projects\\/(\\d+)\\/(.*)$/);
    if (m && !m[2]) return json(data.projects.find((p) => p.id === Number(m[1])) || data.projects[0]);
    if (m && m[2] === 'check/') return json({ status: 'pass', reasons: [] });
    if (m && m[2] === 'ship/') return json({ detail: 'This is a preview: nothing is shipped.' }, 409);
    if (m) return json({});
    if (path === 'hackatime/projects') return json(data.hackatime);
    if (path === 'shop/items/') return json({ results: data.shop });
    if (path === 'shop/orders/') return json({ detail: 'This is a preview: nothing is ordered.' }, 409);
    if (path === 'ledger/') return json({ results: data.ledger });
    return json({}, 404);
  };
  window.confirm = () => true;
  document.addEventListener('click', (e) => {
    const a = e.target.closest && e.target.closest('a[href^="/api/"]');
    if (!a) return;
    e.preventDefault();
    if (a.getAttribute('href').startsWith('/api/v1/auth/login')) parent.postMessage({ type: 'ysws-preview-auth', signedIn: true }, '*');
  }, true);
})();`

function buildDoc(assets: Assets, bp: Blueprint, signedIn: boolean): string {
  const fe = bp.frontend
  const config = {
    accent: fe.accent, logo: fe.logo, theme: fe.theme, hero_title: fe.hero_title, hero_text: fe.hero_text,
    sections: { ...fe.sections, shop: fe.sections.shop && bp.modules.shop },
  }
  const safe = (s: string) => s.replace(/<\/(script)/gi, '<\\/$1')
  const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)
  return assets.html
    .replace('{{TITLE}}', esc(bp.program.name || 'Preview'))
    .replace('{{CONFIG}}', safe(JSON.stringify(config)))
    .replace('<link rel="stylesheet" href="/static/site/app.css">', `<style>${assets.css}</style>`)
    .replace('<script src="/static/site/app.js" defer></script>', '')
    .replace(
      '</body>',
      `<script type="application/json" id="preview-data">${safe(JSON.stringify(sampleData(bp, signedIn)))}</script>` +
        `<script>${MOCK}</script><script>${safe(assets.js)}</script></body>`,
    )
}

/** The generated starter site, live, with sample data. Nothing leaves the frame. */
export function SitePreview({ bp, compact = false, onExpand }: { bp: Blueprint; compact?: boolean; onExpand?: () => void }) {
  const [assets, setAssets] = useState<Assets | null>(null)
  const [failed, setFailed] = useState(false)
  const [signedIn, setSignedIn] = useState(true)
  const frame = useRef<HTMLIFrameElement>(null)
  const box = useRef<HTMLDivElement>(null)
  const [doc, setDoc] = useState('')
  const [device, setDevice] = useState<'desktop' | 'phone'>('desktop')
  const [boxWidth, setBoxWidth] = useState(600)
  useEffect(() => {
    if (!box.current) return
    const ro = new ResizeObserver(([entry]) => setBoxWidth(entry.contentRect.width))
    ro.observe(box.current)
    return () => ro.disconnect()
  }, [assets])

  useEffect(() => {
    loadAssets().then(setAssets).catch(() => setFailed(true))
  }, [])
  // Rebuild a moment after the choices stop changing.
  const key = useMemo(() => JSON.stringify([bp.program, bp.currency, bp.rules, bp.signin, bp.modules, bp.ship_fields, bp.frontend]), [bp])
  useEffect(() => {
    if (!assets) return
    const t = setTimeout(() => setDoc(buildDoc(assets, bp, signedIn)), 300)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assets, key, signedIn])
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.source === frame.current?.contentWindow && e.data?.type === 'ysws-preview-auth') setSignedIn(Boolean(e.data.signedIn))
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [])

  if (!bp.frontend.enabled) return null
  if (failed) return <p className="text-sm text-stone-500">The preview couldn’t load.</p>

  const frameEl = (
    <iframe
      ref={frame}
      title="Starter site preview"
      sandbox="allow-scripts"
      srcDoc={doc}
      className={compact ? 'pointer-events-none h-[700px] w-[1100px] origin-top-left scale-[0.27] border-0' : 'h-[560px] w-full border-0'}
    />
  )

  if (compact) {
    return (
      <button type="button" onClick={onExpand} className="group block w-full overflow-hidden rounded-2xl text-left ring-1 ring-stone-200 hover:ring-orange-400" aria-label="Open the starter site preview">
        <div className="flex items-center gap-2 border-b border-stone-100 bg-surface px-3 py-2 text-xs font-semibold text-stone-500">
          <Eye className="size-3.5" /> Your site at /app/
          <Maximize2 className="ml-auto size-3.5 opacity-0 transition group-hover:opacity-100" />
        </div>
        <div className="h-[190px] overflow-hidden bg-stone-50">{frameEl}</div>
      </button>
    )
  }
  const width = device === 'desktop' ? 1100 : 390
  const scale = Math.min(1, boxWidth / width)
  const height = 640
  return (
    <div className="overflow-hidden rounded-2xl ring-1 ring-stone-200">
      <div className="flex items-center gap-2 border-b border-stone-100 bg-surface px-3 py-2 text-sm">
        <span className="flex gap-1.5" aria-hidden><i className="size-2.5 rounded-full bg-red-400" /><i className="size-2.5 rounded-full bg-amber-400" /><i className="size-2.5 rounded-full bg-emerald-400" /></span>
        <span className="ml-2 truncate font-mono text-xs text-stone-500">your-backend/app/</span>
        <div className="ml-auto inline-flex rounded-full bg-stone-100 p-0.5">
          {(['desktop', 'phone'] as const).map((d) => (
            <button key={d} type="button" aria-label={d} onClick={() => setDevice(d)} className={`grid size-6 place-items-center rounded-full ${device === d ? 'bg-surface shadow-sm' : 'text-stone-500'}`}>
              {d === 'desktop' ? <Monitor className="size-3.5" /> : <Smartphone className="size-3.5" />}
            </button>
          ))}
        </div>
        <button type="button" onClick={() => setSignedIn((v) => !v)} className=" inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium text-stone-600 hover:bg-stone-100">
          {signedIn ? <><LogOut className="size-3.5" /> View signed out</> : <><LogIn className="size-3.5" /> View signed in</>}
        </button>
      </div>
      <div ref={box} className="flex justify-center bg-stone-100" style={{ height: height * scale }}>
        <iframe
          ref={frame}
          title="Starter site preview"
          sandbox="allow-scripts"
          srcDoc={doc}
          className="shrink-0 origin-top border-0 bg-white"
          style={{ width, height, transform: `scale(${scale})` }}
        />
      </div>
      <p className="border-t border-stone-100 bg-surface px-3 py-2 text-xs text-stone-500">Live preview with sample data. Click around: nothing is saved or sent.</p>
    </div>
  )
}
