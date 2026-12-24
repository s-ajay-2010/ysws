// The backend, drawn as a parcel's shipping label: what it pays sits in the
// postage stamp, the repo name is printed as a barcode, and once nothing needs
// fixing the label gets its "ready to ship" postmark.
import { slugify, stageLabel, type Blueprint } from './blueprint'

export type LabelRow = { label: string; value: React.ReactNode }

export function labelRows(bp: Blueprint, language?: string): LabelRow[] {
  const m = bp.multipliers
  const own = bp.reviews.mode !== 'ari'
  const payout = bp.payouts.blocks
    .map((b) =>
      b.type === 'quality' ? `quality ×${m.quality.min}–${m.quality.max}`
      : b.type === 'first_ship' ? `first ship ×${m.first_ship.multiplier}`
      : b.type === 'streak' ? `streak up to ×${m.streak.max}`
      : b.type === 'events' ? `${bp.events.length} event${bp.events.length === 1 ? '' : 's'}`
      : b.type === 'bonus' ? `+${b.amount} ${b.label}`
      : b.type === 'cap' ? `cap ${b.max}` : '',
    )
    .filter(Boolean)
  const rows: LabelRow[] = [
    { label: 'Payout', value: payout.length ? `hours × rate, then ${payout.join(', ')}` : 'hours × rate' },
    {
      label: 'Reviews',
      value:
        bp.reviews.mode === 'ari'
          ? 'Ari'
          : (bp.reviews.mode === 'other' ? `${bp.reviews.platform?.platform_name ?? 'another platform'}, until then ` : '') +
            bp.reviews.stages.map(stageLabel).join(', then '),
    },
  ]
  if (own) rows.push({ label: 'Reviewers paid', value: bp.reviewer_pay.enabled ? `${bp.reviewer_pay.per_review} ${bp.currency.symbol} a review` : 'No' })
  if (bp.ship_fields.length) rows.push({ label: 'Ship form asks', value: bp.ship_fields.map((f) => f.label).join(', ') })
  rows.push(
    { label: 'Site', value: bp.frontend.enabled ? 'Starter site at /app/' : 'Bring your own' },
    {
      label: 'Extras',
      value: [bp.modules.shop && 'Shop', bp.modules.slack && 'Slack', bp.modules.airtable && 'Airtable', bp.signin.require_verification && 'verified Hack Clubbers only']
        .filter(Boolean)
        .join(', ') || 'None',
    },
  )
  if (language) rows.push({ label: 'Written in', value: language })
  return rows
}

/** Bars from the repo name: each character sets three bar widths. */
function Barcode({ text }: { text: string }) {
  const bars: { x: number; w: number }[] = []
  let x = 0
  for (const ch of text.slice(0, 28)) {
    const c = ch.charCodeAt(0)
    for (const w of [1 + (c % 3), 1 + ((c >> 2) % 2), 1 + ((c >> 3) % 3)]) {
      bars.push({ x, w })
      x += w + 1 + ((c >> w) % 2)
    }
  }
  return (
    <svg aria-hidden viewBox={`0 0 ${Math.max(x, 1)} 10`} preserveAspectRatio="none" className="h-9 w-full text-stone-900">
      {bars.map((b) => (
        <rect key={b.x} x={b.x} width={b.w} height="10" fill="currentColor" />
      ))}
    </svg>
  )
}

export function ShippingLabel({
  bp,
  ready,
  status,
  language,
  children,
}: {
  bp: Blueprint
  /** Draw the postmark. */
  ready: boolean
  /** Short line under the barcode: "2 things to fix", "Checking…". */
  status?: React.ReactNode
  language?: string
  /** Below the tear line: what still needs fixing, a demo control… */
  children?: React.ReactNode
}) {
  const repo = `${bp.program.slug || slugify(bp.program.name) || 'ysws'}-backend`
  return (
    <div className="parcel-label rounded-2xl bg-surface text-stone-900">
      <div className="relative p-5">
        <div className="flex items-start gap-4">
          <div className="min-w-0 flex-1">
            <p className="text-sm text-stone-500">From</p>
            <p className="truncate text-2xl leading-tight font-bold">{bp.program.name || 'Your program'}</p>
            <p className="mt-0.5 truncate text-sm text-stone-500">{bp.program.tagline || 'You Ship, We Ship.'}</p>
          </div>
          <div className="stamp shrink-0 text-center" title="What an approved hour pays">
            <span className="block text-2xl leading-none font-bold tabular-nums">{bp.currency.per_hour}</span>
            <span className="mt-1 block text-xs leading-tight">{bp.currency.symbol} an hour</span>
          </div>
        </div>

        <dl className="mt-5 grid grid-cols-[7.5rem_minmax(0,1fr)] border-t-2 border-stone-900 text-sm">
          {labelRows(bp, language).map((row) => (
            <div key={row.label} className="contents">
              <dt className="border-b border-stone-200 py-2 pr-3 text-stone-500">{row.label}</dt>
              <dd className="border-b border-stone-200 py-2">{row.value}</dd>
            </div>
          ))}
        </dl>

        <div className="mt-4">
          <Barcode text={repo} />
          <div className="mt-1.5 flex items-baseline justify-between gap-3 text-xs">
            <span className="truncate text-stone-600 tabular-nums">{repo}</span>
            <span aria-live="polite" className="shrink-0 text-stone-500">{status}</span>
          </div>
        </div>
        {ready && (
          <div aria-label="Ready to ship" role="img" className="postmark pointer-events-none absolute right-4 bottom-1">
            <span>Ready to ship</span>
          </div>
        )}
      </div>

      {children && <div className="tear-line px-5 pt-4 pb-5">{children}</div>}
    </div>
  )
}
