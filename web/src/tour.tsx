import { ArrowLeft, ArrowRight, X } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

/** One stop of the tour: the element marked data-tour="<target>" and what it does. */
export type TourStop = { target: string; title: string; text: string }

const DONE_KEY = 'ysws-builder:toured'
const PAD = 8 // space between the element and the spotlight's edge
const GAP = 18 // space between the spotlight and the card
const CARD_W = 320

export function hasToured(): boolean {
  try {
    return localStorage.getItem(DONE_KEY) === '1'
  } catch {
    return true
  }
}

function markToured() {
  try {
    localStorage.setItem(DONE_KEY, '1')
  } catch {
    /* private mode: it shows again next time, which is fine */
  }
}

type Rect = { top: number; left: number; width: number; height: number }
type Side = 'right' | 'left' | 'bottom' | 'top'

const find = (target: string) => document.querySelector<HTMLElement>(`[data-tour="${target}"]`)

const sameRect = (a: Rect | null, b: Rect | null) =>
  a === b || (!!a && !!b && a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height)

function measure(target: string): Rect | null {
  const el = find(target)
  if (!el) return null
  const r = el.getBoundingClientRect()
  if (!r.width && !r.height) return null
  return { top: r.top - PAD, left: r.left - PAD, width: r.width + PAD * 2, height: r.height + PAD * 2 }
}

/** Where the card goes: beside the spotlight where it fits, else under or over it. */
function place(rect: Rect, cardH: number): { side: Side; top: number; left: number; arrow: number } {
  const vw = window.innerWidth
  const vh = window.innerHeight
  const clampY = (y: number) => Math.min(Math.max(y, 12), vh - cardH - 12)
  const clampX = (x: number) => Math.min(Math.max(x, 12), vw - CARD_W - 12)
  const midY = rect.top + rect.height / 2
  const midX = rect.left + rect.width / 2
  if (rect.left + rect.width + GAP + CARD_W + 12 <= vw) {
    const top = clampY(midY - cardH / 2)
    return { side: 'right', top, left: rect.left + rect.width + GAP, arrow: midY - top }
  }
  if (rect.left - GAP - CARD_W >= 12) {
    const top = clampY(midY - cardH / 2)
    return { side: 'left', top, left: rect.left - GAP - CARD_W, arrow: midY - top }
  }
  if (rect.top + rect.height + GAP + cardH + 12 <= vh) {
    const left = clampX(midX - CARD_W / 2)
    return { side: 'bottom', top: rect.top + rect.height + GAP, left, arrow: midX - left }
  }
  const left = clampX(midX - CARD_W / 2)
  return { side: 'top', top: Math.max(rect.top - GAP - cardH, 12), left, arrow: midX - left }
}

/**
 * A first-run walkthrough: the page dims, the part being explained lights up,
 * and a card beside it points at it with an arrow. Shown once; the account
 * menu can start it again. Esc skips, arrow keys move.
 */
export function Tour({ stops, open, onClose }: { stops: TourStop[]; open: boolean; onClose: () => void }) {
  const [index, setIndex] = useState(0)
  const [rect, setRect] = useState<Rect | null>(null)
  const [cardH, setCardH] = useState(180)
  const card = useRef<HTMLDivElement>(null)
  const next = useRef<HTMLButtonElement>(null)
  const stop = stops[index]

  const finish = useCallback(() => {
    markToured()
    setIndex(0)
    onClose()
  }, [onClose])

  // Bring the part into view, then follow it while the page scrolls or resizes.
  useEffect(() => {
    if (!open || !stop) return
    find(stop.target)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    // Measure at most once a frame, and only re-render when it moved.
    let frame = 0
    const measureNow = () => {
      frame = 0
      const next = measure(stop.target)
      setRect((prev) => (sameRect(prev, next) ? prev : next))
    }
    const follow = () => {
      if (!frame) frame = requestAnimationFrame(measureNow)
    }
    // Follow the smooth scroll into view for its first moments.
    const until = performance.now() + 700
    let settling = 0
    const tick = () => {
      measureNow()
      if (performance.now() < until) settling = requestAnimationFrame(tick)
    }
    tick()
    window.addEventListener('resize', follow)
    window.addEventListener('scroll', follow, true)
    return () => {
      cancelAnimationFrame(frame)
      cancelAnimationFrame(settling)
      window.removeEventListener('resize', follow)
      window.removeEventListener('scroll', follow, true)
    }
  }, [open, stop])

  useLayoutEffect(() => {
    if (card.current) setCardH(card.current.offsetHeight)
  }, [index, open, rect?.width])

  useEffect(() => {
    if (open) next.current?.focus({ preventScroll: true })
  }, [open, index])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') finish()
      else if (e.key === 'ArrowRight') setIndex((i) => Math.min(i + 1, stops.length - 1))
      else if (e.key === 'ArrowLeft') setIndex((i) => Math.max(i - 1, 0))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, finish, stops.length])

  if (!open || !stop) return null
  const spot = rect ?? { top: window.innerHeight / 2, left: window.innerWidth / 2, width: 0, height: 0 }
  const pos = place(spot, cardH)
  const last = index === stops.length - 1
  const arrowStyle =
    pos.side === 'right' || pos.side === 'left'
      ? { top: Math.min(Math.max(pos.arrow, 20), cardH - 20), [pos.side === 'right' ? 'left' : 'right']: -6 }
      : { left: Math.min(Math.max(pos.arrow, 20), CARD_W - 20), [pos.side === 'bottom' ? 'top' : 'bottom']: -6 }

  return createPortal(
    <div className="fixed inset-0 z-[100]" role="dialog" aria-modal="true" aria-labelledby="tour-title">
      {/* The dim layer is the spotlight's own shadow, so the lit part stays sharp. */}
      <div
        className="tour-spot pointer-events-none fixed rounded-2xl"
        style={{
          top: spot.top,
          left: spot.left,
          width: spot.width,
          height: spot.height,
          boxShadow:
            '0 0 0 2px var(--color-accent-500), 0 0 0 6px color-mix(in oklab, var(--color-accent-500) 25%, transparent), 0 0 0 9999px rgb(12 10 9 / 0.72)',
        }}
      />
      {/* Clicks outside the card do nothing (the page under it is for looking). */}
      <div className="fixed inset-0" onClick={(e) => e.stopPropagation()} />
      <div
        ref={card}
        key={index}
        className="pop-in glass fixed rounded-3xl p-5"
        style={{ top: pos.top, left: pos.left, width: CARD_W }}
      >
        <span aria-hidden className={`tour-arrow tour-arrow-${pos.side} absolute size-3 rotate-45 bg-surface`} style={arrowStyle} />
        <div className="flex items-center justify-between">
          <span className="tabular-nums text-xs font-medium text-accent-600">
            {index + 1} of {stops.length}
          </span>
          <button type="button" onClick={finish} aria-label="Skip the tour" className="rounded-full p-1 text-stone-400 hover:bg-stone-900/5 hover:text-stone-700">
            <X className="size-4" />
          </button>
        </div>
        <h3 id="tour-title" className="mt-2 text-lg font-semibold tracking-tight">
          {stop.title}
        </h3>
        <p className="mt-1 text-sm text-stone-600">{stop.text}</p>
        <div className="mt-5 flex items-center gap-2">
          <div className="flex flex-1 gap-1" aria-hidden>
            {stops.map((s, i) => (
              <span key={s.target} className={`h-1.5 rounded-full transition-all ${i === index ? 'w-4 bg-accent-500' : 'w-1.5 bg-stone-300'}`} />
            ))}
          </div>
          {index > 0 && (
            <button type="button" onClick={() => setIndex(index - 1)} className="inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-sm whitespace-nowrap text-stone-600 hover:bg-stone-900/5">
              <ArrowLeft className="size-3.5" /> Back
            </button>
          )}
          <button
            ref={next}
            type="button"
            onClick={() => (last ? finish() : setIndex(index + 1))}
            className="inline-flex items-center gap-1 rounded-full bg-accent-600 px-4 py-1.5 text-sm font-medium whitespace-nowrap text-white hover:bg-accent-700"
          >
            {last ? 'Start building' : 'Next'} {!last && <ArrowRight className="size-3.5" />}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
