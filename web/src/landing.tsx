import { useState } from 'react'
import { devLogin, type Config } from './api'
import { ThemeSwitch } from './account'
import { BACKENDS, type Blueprint } from './blueprint'
import { ShippingLabel } from './label'

const STEPS = [
  { title: 'Set the rules', text: 'What an hour pays, who reviews a ship, what counts as a real project, and what’s in the shop. The label fills in as you go.' },
  { title: 'Get the repo', text: 'We create a GitHub repository with your backend, its tests and CI, and a README with the deploy steps. Or download a zip.' },
  { title: 'Deploy and build your site', text: 'Use the starter site on day one, or build your own on the documented API. The backend part is done.' },
]

const INSIDE = [
  ['Payouts', 'Currency per approved hour, quality scores, first-ship and streak bonuses, caps.'],
  ['Events', 'Double-hours weekends or review blitzes, with their own multipliers for ships and reviewers.'],
  ['Reviews', 'A fraud check and review passes in any order, a different reviewer for each pass. Or hand reviews to Ari.'],
  ['Fraud flags', 'Too many hours a day, untrusted Hackatime accounts and reused repos are flagged before anyone is paid.'],
  ['Ship rules', 'Required languages, source files and minimum hours, checked against Hackatime and GitHub.'],
  ['Shop', 'Items, stock, orders and fulfilment, paid in your program’s currency.'],
]

function sample(defaults: Blueprint): Blueprint {
  const bp = structuredClone(defaults)
  bp.program.name = 'Pixel Forge'
  bp.program.slug = 'pixel-forge'
  bp.program.tagline = 'Make a game, get a game.'
  return bp
}

export function Landing({ config, onSignedIn }: { config: Config; onSignedIn: () => void }) {
  const signin = new URLSearchParams(window.location.search).get('signin')
  const failed = signin === 'failed'
  const banned = signin === 'banned'
  const [busy, setBusy] = useState(false)
  const [hours, setHours] = useState(12)
  const signIn = config.signin_enabled ? '/api/auth/login' : undefined
  const dev = () => {
    setBusy(true)
    devLogin().then(onSignedIn).finally(() => setBusy(false))
  }
  const bp = sample(config.defaults)
  const pay = hours * bp.currency.per_hour

  return (
    <div className="min-h-screen">
      <header className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 sm:px-6">
        <span className="grid size-8 place-items-center rounded-xl bg-accent-600 text-sm font-bold text-white">Y</span>
        <span className="text-lg font-bold">YSWS Builder</span>
        <div className="ml-auto flex items-center gap-2">
          <ThemeSwitch />
          {config.dev_login && (
            <button type="button" onClick={dev} disabled={busy} className="rounded-full px-3 py-1.5 text-sm text-stone-500 hover:bg-stone-100">
              Dev sign-in
            </button>
          )}
          {signIn && (
            <a href={signIn} className="rounded-full bg-stone-900 px-4 py-1.5 text-sm font-bold text-stone-50 hover:bg-stone-700">
              Sign in
            </a>
          )}
        </div>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-4 pt-12 pb-20 sm:px-6 lg:grid-cols-[minmax(0,1fr)_26rem] lg:pt-20">
          <div>
            {failed && <p className="mb-6 inline-block rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">That sign-in didn’t work. Try again.</p>}
            {banned && <p className="mb-6 inline-block rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">This account can’t use the builder. Contact the builder’s admins if you think that’s a mistake.</p>}
            <h1 className="max-w-[14ch] text-balance text-5xl leading-[1.02] font-bold sm:text-6xl">Set the rules. We pack the backend.</h1>
            <p className="mt-6 max-w-[56ch] text-lg text-stone-600">
              For Hack Club organizers running a You Ship, We Ship program. Choose how hours pay out, how ships get
              reviewed and what the shop sells. You get a tested backend in a GitHub repo, ready to deploy.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-x-5 gap-y-3">
              {signIn ? (
                <a href={signIn} className="rounded-full bg-accent-600 px-6 py-3 font-bold text-white hover:bg-accent-700">
                  Sign in with Hack Club
                </a>
              ) : (
                <p className="rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-900">Hack Club sign-in isn’t set up on this builder yet.</p>
              )}
              <span className="max-w-[32ch] text-sm text-stone-500">For organizers who’ve signed the Hack Club NDA.</span>
            </div>
          </div>

          <div className="rise">
            <ShippingLabel bp={bp} ready status="Example">
              <label htmlFor="demo-hours" className="flex items-baseline justify-between gap-3 text-sm">
                <span>A ship with <b className="tabular-nums">{hours} hours</b> pays</span>
                <span className="text-xl font-bold tabular-nums">
                  {pay} {bp.currency.symbol}
                </span>
              </label>
              <input
                id="demo-hours"
                type="range"
                min={1}
                max={60}
                value={hours}
                onChange={(e) => setHours(Number(e.target.value))}
                className="mt-3 w-full accent-[var(--color-accent-600)]"
              />
              <p className="mt-1 text-xs text-stone-500">Before multipliers. You set the rate, the bonuses and the cap.</p>
            </ShippingLabel>
          </div>
        </section>

        <section className="border-y border-stone-200 bg-surface">
          <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
            <h2 className="text-3xl font-bold text-balance">How it works</h2>
            <ol className="mt-8 grid gap-10 md:grid-cols-3">
              {STEPS.map((step, i) => (
                <li key={step.title}>
                  <span className="text-5xl leading-none font-bold text-accent-600 tabular-nums">{i + 1}</span>
                  <p className="mt-3 text-lg font-bold">{step.title}</p>
                  <p className="mt-1 max-w-[40ch] text-stone-600">{step.text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="mx-auto grid max-w-6xl gap-12 px-4 py-16 sm:px-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
          <div>
            <h2 className="text-3xl font-bold text-balance">What’s in the box</h2>
            <p className="mt-3 text-stone-600">Every backend comes with all of it. Turn off what your program doesn’t need.</p>
          </div>
          <dl className="grid gap-x-10 sm:grid-cols-2">
            {INSIDE.map(([term, text]) => (
              <div key={term} className="border-t border-stone-200 py-4">
                <dt className="font-bold">{term}</dt>
                <dd className="mt-1 text-stone-600">{text}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="mx-auto max-w-6xl px-4 pb-20 sm:px-6">
          <h2 className="text-3xl font-bold text-balance">In the language your team writes</h2>
          <ul className="mt-6 grid gap-4 sm:grid-cols-3">
            {BACKENDS.map((b) => (
              <li key={b.key} className="rounded-2xl bg-surface p-5 surface-raised">
                <p className="flex items-baseline justify-between">
                  <span className="text-xl font-bold">{b.name}</span>
                  <span className="text-sm text-stone-500">{b.ready ? b.framework : `${b.framework}, soon`}</span>
                </p>
                <p className="mt-2 text-sm text-stone-600">{b.text}</p>
              </li>
            ))}
          </ul>
        </section>
      </main>

      <footer className="border-t border-stone-200 py-8">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 text-sm text-stone-500 sm:px-6">
          <span>YSWS Builder, for Hack Club You Ship, We Ship organizers</span>
          <a href="https://hackclub.com" className="ml-auto hover:text-stone-900">
            hackclub.com
          </a>
        </div>
      </footer>
    </div>
  )
}
