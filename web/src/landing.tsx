import { CalendarClock, Gavel, Layers, Rocket, ShieldAlert, ShoppingBag, Wallet } from 'lucide-react'
import { useState, type CSSProperties } from 'react'
import { devLogin, type Config } from './api'
import { ThemeSwitch } from './account'

const FEATURES = [
  { icon: Wallet, title: 'Payouts & multipliers', text: 'Currency per approved hour, quality scores, first-ship and streak bonuses that stack.' },
  { icon: CalendarClock, title: 'Limited-time events', text: 'Double-hours weekends or review blitzes, with separate multipliers for ships and reviewers.' },
  { icon: Gavel, title: 'Your own reviews', text: 'Fraud check, 1st and 2nd pass in any order, a different reviewer for each review, a built-in panel. Or use Ari.' },
  { icon: ShieldAlert, title: 'Fraud flags', text: 'Suspicious hours, untrusted Hackatime accounts and reused repos flagged before anyone is paid.' },
  { icon: ShoppingBag, title: 'Shop', text: 'Items, stock, orders and fulfilment, paid in your program’s currency.' },
  { icon: Layers, title: 'Ship rules', text: 'Required languages, source files and minimum hours, checked against Hackatime and GitHub.' },
]

const STEPS = [
  { title: 'Pick your rules', text: 'Walk through payouts, events, reviews, ship rules and extras. A live summary shows the backend as you go.' },
  { title: 'Get a repo', text: 'Connect GitHub and we create a repository with your backend, a README with deploy steps and CI. Or download a zip.' },
  { title: 'Build your frontend', text: 'Deploy it, then design the site you want on its documented API. The backend part is done.' },
]

export function Landing({ config, onSignedIn }: { config: Config; onSignedIn: () => void }) {
  const failed = new URLSearchParams(window.location.search).get('signin') === 'failed'
  const [busy, setBusy] = useState(false)
  const signIn = config.signin_enabled ? '/api/auth/login' : undefined
  const dev = () => {
    setBusy(true)
    devLogin().then(onSignedIn).finally(() => setBusy(false))
  }

  return (
    <div className="relative min-h-screen overflow-hidden">
      {/* The glow from the link-preview image */}
      <div aria-hidden className="pointer-events-none absolute -top-48 -right-40 size-[38rem] rounded-full bg-orange-600/15 blur-3xl" />
      <div aria-hidden className="pointer-events-none absolute top-[28rem] -right-24 size-[26rem] rounded-full bg-amber-500/10 blur-3xl" />

      <header className="relative z-10 mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 sm:px-6">
        <span className="grid size-8 place-items-center rounded-xl bg-orange-600 text-sm font-bold text-white">Y</span>
        <span className="text-lg font-bold tracking-tight">YSWS Builder</span>
        <div className="ml-auto flex items-center gap-2">
          <ThemeSwitch />
          {config.dev_login && (
            <button type="button" onClick={dev} disabled={busy} className="rounded-full px-3 py-1.5 text-sm text-stone-500 hover:bg-stone-100">
              Dev sign-in
            </button>
          )}
          {signIn && (
            <a href={signIn} className="rounded-full bg-stone-900 px-4 py-1.5 text-sm font-semibold text-stone-50 hover:bg-stone-700">
              Sign in
            </a>
          )}
        </div>
      </header>

      <main className="relative z-10">
        <section className="mx-auto max-w-6xl px-4 pt-16 pb-20 sm:px-6 sm:pt-24">
          {failed && <p className="mb-6 inline-block rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">That sign-in didn’t work. Try again.</p>}
          <p className="rise text-sm font-semibold tracking-wider text-orange-600 uppercase" style={order(0)}>A Hack Club You Ship, We Ship tool</p>
          <h1 style={order(1)} className="rise mt-4 text-5xl leading-[1.05] font-extrabold tracking-tight sm:text-7xl">
            Your YSWS backend,
            <br />
            <span className="bg-gradient-to-r from-orange-600 to-amber-500 bg-clip-text text-transparent">made to order.</span>
          </h1>
          <p style={order(2)} className="rise mt-6 max-w-2xl text-lg text-stone-500 sm:text-xl">
            Payouts, multipliers, events, a two-reviewer pipeline, fraud checks and a shop. Pick your rules, get a
            ready-to-deploy repo on GitHub, and spend your time on the frontend instead.
          </p>
          <div style={order(3)} className="rise mt-8 flex flex-wrap items-center gap-3">
            {signIn ? (
              <a href={signIn} className="inline-flex items-center gap-2 rounded-full bg-orange-600 px-6 py-3 font-semibold text-white shadow-sm shadow-orange-600/20 hover:bg-orange-700">
                <Rocket className="size-4" /> Start building
              </a>
            ) : (
              <p className="rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-900">Hack Club sign-in isn’t set up on this builder yet.</p>
            )}
            <span className="text-sm text-stone-500">Sign in with Hack Club. For organizers who’ve signed the Hack Club NDA.</span>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 pb-20 sm:px-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, text }, i) => (
              <div key={title} style={order(4 + i)} className="rise rounded-3xl bg-surface p-6 surface-raised">
                <div className="grid size-10 place-items-center rounded-xl bg-orange-50 text-orange-600">
                  <Icon className="size-5" />
                </div>
                <p className="mt-4 font-semibold">{title}</p>
                <p className="mt-1 text-sm text-stone-500">{text}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 pb-24 sm:px-6">
          <h2 className="text-2xl font-semibold tracking-tight">How it works</h2>
          <ol className="mt-6 grid gap-4 md:grid-cols-3">
            {STEPS.map((step, i) => (
              <li key={step.title} className="rounded-3xl bg-stone-100/70 p-6">
                <span className="grid size-8 place-items-center rounded-full bg-stone-900 text-sm font-bold text-stone-50">{i + 1}</span>
                <p className="mt-4 font-semibold">{step.title}</p>
                <p className="mt-1 text-sm text-stone-500">{step.text}</p>
              </li>
            ))}
          </ol>
        </section>
      </main>

      <footer className="relative z-10 border-t border-stone-200/70 py-8">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 text-sm text-stone-500 sm:px-6">
          <span>YSWS Builder · for Hack Club You Ship, We Ship organizers</span>
          <a href="https://hackclub.com" className="ml-auto hover:text-stone-800">
            hackclub.com
          </a>
        </div>
      </footer>
    </div>
  )
}

/** Stagger order for the arrival animation (.rise reads --i). */
function order(i: number) {
  return { '--i': i } as CSSProperties
}
