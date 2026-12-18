// Light / dark / system theme, kept in localStorage. index.html applies it
// before the first paint so the page never flashes the wrong colours.
import { useEffect, useState } from 'react'

export type Theme = 'light' | 'dark' | 'system'
const KEY = 'ysws-builder-theme'
const media = () => window.matchMedia('(prefers-color-scheme: dark)')

export function storedTheme(): Theme {
  const value = localStorage.getItem(KEY)
  return value === 'light' || value === 'dark' ? value : 'system'
}

export function applyTheme(theme: Theme) {
  const dark = theme === 'dark' || (theme === 'system' && media().matches)
  document.documentElement.classList.toggle('dark', dark)
}

const EVENT = 'ysws-builder-theme'

export function useTheme(): [Theme, (t: Theme) => void, boolean] {
  const [theme, setLocal] = useState<Theme>(storedTheme)
  // Every switch on the page shows the same choice.
  useEffect(() => {
    const sync = (e: Event) => setLocal((e as CustomEvent<Theme>).detail)
    window.addEventListener(EVENT, sync)
    return () => window.removeEventListener(EVENT, sync)
  }, [])
  const setTheme = (t: Theme) => window.dispatchEvent(new CustomEvent(EVENT, { detail: t }))
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'))
  useEffect(() => {
    applyTheme(theme)
    setDark(document.documentElement.classList.contains('dark'))
    if (theme === 'system') localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, theme)
    const onChange = () => {
      if (theme === 'system') {
        applyTheme('system')
        setDark(media().matches)
      }
    }
    const m = media()
    m.addEventListener('change', onChange)
    return () => m.removeEventListener('change', onChange)
  }, [theme])
  return [theme, setTheme, dark]
}
