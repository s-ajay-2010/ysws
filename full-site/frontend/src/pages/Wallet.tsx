import { useInfiniteQuery } from '@tanstack/react-query'
import { ArrowDownLeft, ArrowUpRight, Coins, Receipt } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button, Card, EmptyState, ErrorNote, PageHeader, Spinner } from '../components/ui'
import { api, type LedgerEntry, type Page } from '../lib/api'
import { date, hours } from '../lib/format'
import { useSession } from '../lib/session'

const KIND_LABEL: Record<LedgerEntry['kind'], string> = {
  ship: 'Approved project',
  purchase: 'Shop order',
  refund: 'Refund',
  adjustment: 'Adjustment',
}

export default function Wallet() {
  const { program, user, rules } = useSession()
  const ledger = useInfiniteQuery({
    queryKey: ['ledger'],
    queryFn: ({ pageParam }) => api<Page<LedgerEntry>>(pageParam),
    initialPageParam: '/api/v1/ledger/?mine=1',
    // The API hands back absolute links; keep only path and query (same origin).
    getNextPageParam: (last) => (last.next ? new URL(last.next).pathname + new URL(last.next).search : undefined),
  })
  const rows = ledger.data?.pages.flatMap((p) => p.results) ?? []
  const earned = rows.filter((r) => r.amount > 0).reduce((s, r) => s + r.amount, 0)

  return (
    <div>
      <PageHeader title="Wallet" subtitle={`Every ${program.currency_name} you’ve earned and spent.`} />
      <div className="mb-10 grid gap-4 sm:grid-cols-2">
        <Card className="bg-gradient-to-br from-orange-500 to-rose-600 text-white ring-0">
          <p className="flex items-center gap-2 text-sm text-orange-100">
            <Coins className="size-4" /> Balance
          </p>
          <p className="mt-2 text-5xl font-black tabular-nums">
            {user?.balance.toLocaleString()} <span className="text-2xl font-semibold opacity-80">{program.currency_symbol}</span>
          </p>
          <Link to="/shop" className="mt-4 inline-block text-sm font-medium underline-offset-4 hover:underline">
            Spend it in the shop →
          </Link>
        </Card>
        <Card>
          <p className="text-sm text-stone-500">How you earn</p>
          <p className="mt-2 text-3xl font-bold">
            {rules.currency_per_hour} {program.currency_symbol} <span className="text-lg font-medium text-stone-500">per approved hour</span>
          </p>
          {!ledger.hasNextPage && rows.length > 0 && (
            <p className="mt-3 text-sm text-stone-500">
              {earned.toLocaleString()} {program.currency_symbol} earned so far.
            </p>
          )}
        </Card>
      </div>

      <h2 className="mb-4 text-lg font-semibold">History</h2>
      {ledger.isPending ? (
        <Spinner />
      ) : ledger.isError ? (
        <ErrorNote error={ledger.error} />
      ) : !rows.length ? (
        <EmptyState icon={<Receipt className="size-6" />} title="Nothing here yet">
          Ship a project. When it’s approved, your {program.currency_name} show up here.
        </EmptyState>
      ) : (
        <Card className="divide-y divide-stone-100 p-0">
          {rows.map((row) => {
            const credit = row.amount > 0
            return (
              <div key={row.id} className="flex items-center gap-4 px-5 py-4">
                <span
                  className={`grid size-10 shrink-0 place-items-center rounded-2xl ${credit ? 'bg-emerald-50 text-emerald-600' : 'bg-stone-100 text-stone-500'}`}
                >
                  {credit ? <ArrowDownLeft className="size-5" /> : <ArrowUpRight className="size-5" />}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium">{row.reason || KIND_LABEL[row.kind]}</p>
                  <p className="text-sm text-stone-500">
                    {KIND_LABEL[row.kind]} · {date(row.created_at)}
                    {row.kind === 'ship' && row.seconds > 0 && <> · {hours(row.seconds)} approved</>}
                  </p>
                </div>
                <p className={`font-semibold tabular-nums ${credit ? 'text-emerald-600' : 'text-stone-700'}`}>
                  {credit ? '+' : '−'}
                  {Math.abs(row.amount).toLocaleString()} {program.currency_symbol}
                </p>
              </div>
            )
          })}
        </Card>
      )}
      {ledger.hasNextPage && (
        <div className="mt-6 text-center">
          <Button variant="secondary" onClick={() => ledger.fetchNextPage()} loading={ledger.isFetchingNextPage}>
            Load more
          </Button>
        </div>
      )}
    </div>
  )
}
