import { Coins, LogOut, Menu, Settings, Shield, SlidersHorizontal, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { api, loginUrl } from '../lib/api'
import { useSession } from '../lib/session'
import { ButtonLink } from './ui'

export function Avatar({ name, url, size = 'size-8' }: { name: string; url?: string; size?: string }) {
  const [broken, setBroken] = useState(false)
  if (url && !broken) {
    return <img src={url} alt="" onError={() => setBroken(true)} className={`${size} rounded-full object-cover`} />
  }
  return (
    <span className={`${size} grid place-items-center rounded-full bg-orange-100 text-sm font-bold text-orange-700`}>
      {(name || '?').slice(0, 1).toUpperCase()}
    </span>
  )
}

async function signOut() {
  try {
    await api('/api/v1/auth/logout', { method: 'POST' })
  } finally {
    window.location.href = '/app/'
  }
}

function UserMenu() {
  const { user } = useSession()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false)
    document.addEventListener('click', close)
    return () => document.removeEventListener('click', close)
  }, [])
  if (!user) return null
  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex items-center rounded-full ring-2 ring-transparent transition hover:ring-orange-200"
        aria-label="Account menu"
        aria-expanded={open}
      >
        <Avatar name={user.display_name} url={user.avatar_url} />
      </button>
      {open && (
        <div className="absolute right-0 z-20 mt-2 w-56 overflow-hidden rounded-2xl bg-white py-1 shadow-xl ring-1 ring-stone-200">
          <div className="border-b border-stone-100 px-4 py-3">
            <p className="truncate font-semibold">{user.display_name || 'You'}</p>
            <p className="truncate text-xs text-stone-500">{user.email}</p>
          </div>
          <Link to="/settings" onClick={() => setOpen(false)} className="flex items-center gap-2 px-4 py-2 text-sm hover:bg-stone-50">
            <Settings className="size-4" /> Settings
          </Link>
          {user.is_admin && (
            <>
              <Link to="/setup" onClick={() => setOpen(false)} className="flex items-center gap-2 px-4 py-2 text-sm hover:bg-stone-50">
                <SlidersHorizontal className="size-4" /> Program setup
              </Link>
              <a href="/admin" className="flex items-center gap-2 px-4 py-2 text-sm hover:bg-stone-50">
                <Shield className="size-4" /> Admin panel
              </a>
            </>
          )}
          <button onClick={signOut} className="flex w-full items-center gap-2 px-4 py-2 text-left text-sm text-red-600 hover:bg-red-50">
            <LogOut className="size-4" /> Sign out
          </button>
        </div>
      )}
    </div>
  )
}

export function Layout() {
  const { program, user, shop_open } = useSession()
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [location.pathname])

  const links = user
    ? [
        { to: '/dashboard', label: 'Projects' },
        { to: '/shop', label: 'Shop' },
        { to: '/orders', label: 'Orders' },
        { to: '/wallet', label: 'Wallet' },
      ]
    : [{ to: '/shop', label: 'Shop' }]

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `rounded-full px-3 py-1.5 text-sm font-medium transition ${isActive ? 'bg-stone-900 text-white' : 'text-stone-600 hover:bg-stone-100'}`

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-30 border-b border-stone-200/70 bg-stone-50/80 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-4 px-4 sm:px-6">
          <Link to={user ? '/dashboard' : '/'} className="flex items-center gap-2 font-bold tracking-tight">
            <span className="grid size-8 place-items-center rounded-xl bg-orange-600 text-sm text-white">
              {program.name.slice(0, 1)}
            </span>
            <span className="text-lg">{program.name}</span>
          </Link>
          <nav className="ml-4 hidden items-center gap-1 md:flex">
            {links.map((l) => (
              <NavLink key={l.to} to={l.to} className={linkClass}>
                {l.label}
                {l.to === '/shop' && !shop_open && <span className="ml-1 text-xs opacity-60">(soon)</span>}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3">
            {user ? (
              <>
                <Link
                  to="/wallet"
                  className="flex items-center gap-1.5 rounded-full bg-orange-50 px-3 py-1.5 text-sm font-semibold text-orange-700 ring-1 ring-orange-200 hover:bg-orange-100"
                  title={`Your ${program.currency_name}`}
                >
                  <Coins className="size-4" />
                  <span className="tabular-nums">{user.balance.toLocaleString()}</span>
                  <span className="font-medium opacity-70">{program.currency_symbol}</span>
                </Link>
                <UserMenu />
              </>
            ) : (
              <ButtonLink href={loginUrl()} size="sm">
                Sign in
              </ButtonLink>
            )}
            <button className="rounded-full p-2 hover:bg-stone-100 md:hidden" onClick={() => setMobileOpen((o) => !o)} aria-label="Menu">
              {mobileOpen ? <X className="size-5" /> : <Menu className="size-5" />}
            </button>
          </div>
        </div>
        {mobileOpen && (
          <nav className="flex flex-col gap-1 border-t border-stone-200 px-4 py-3 md:hidden">
            {links.map((l) => (
              <NavLink key={l.to} to={l.to} className={linkClass} onClick={() => setMobileOpen(false)}>
                {l.label}
              </NavLink>
            ))}
          </nav>
        )}
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 sm:px-6">
        <Outlet />
      </main>
      <footer className="border-t border-stone-200/70 py-8 text-center text-sm text-stone-500">
        {program.name} is a <a className="underline hover:text-stone-800" href="https://hackclub.com">Hack Club</a> You Ship, We Ship program.
        {program.slack_channel && <> Questions? Ask in <span className="font-medium text-stone-700">{program.slack_channel}</span>.</>}
      </footer>
    </div>
  )
}
