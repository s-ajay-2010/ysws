import { useQuery } from '@tanstack/react-query'
import { Package } from 'lucide-react'
import { Badge, ButtonLink, Card, EmptyState, ErrorNote, PageHeader, Spinner } from '../components/ui'
import { api, type Order, type Page } from '../lib/api'
import { date, orderStates } from '../lib/format'
import { useSession } from '../lib/session'

export default function Orders() {
  const { program, user } = useSession()
  const orders = useQuery({ queryKey: ['orders'], queryFn: () => api<Page<Order>>('shop/orders/') })
  // Admins get every order from this endpoint; this page is about your own.
  const mine = (orders.data?.results ?? []).filter((o) => !user?.is_admin || o.user === user.id)
  return (
    <div>
      <PageHeader title="Your orders" subtitle="Prizes you’ve ordered and where they are." />
      {orders.isPending ? (
        <Spinner />
      ) : orders.isError ? (
        <ErrorNote error={orders.error} />
      ) : !mine.length ? (
        <EmptyState icon={<Package className="size-6" />} title="No orders yet">
          When you get something from the shop, it shows up here.
          <div className="mt-5">
            <ButtonLink to="/shop">Browse the shop</ButtonLink>
          </div>
        </EmptyState>
      ) : (
        <div className="space-y-3">
          {mine.map((order) => {
            const state = orderStates[order.state]
            return (
              <Card key={order.id} className="flex items-center gap-4 p-4">
                <div className="size-16 shrink-0 overflow-hidden rounded-2xl bg-stone-100">
                  {order.item.image && <img src={order.item.image} alt="" className="size-full object-cover" />}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-semibold">
                    {order.item.name} {order.quantity > 1 && <span className="text-stone-400">× {order.quantity}</span>}
                  </p>
                  <p className="text-sm text-stone-500">Ordered {date(order.placed_at ?? order.created_at)}</p>
                </div>
                <div className="text-right">
                  <Badge tone={state.tone}>{state.label}</Badge>
                  <p className="mt-1 text-sm font-medium tabular-nums">
                    {order.total_amount.toLocaleString()} {program.currency_symbol}
                  </p>
                </div>
              </Card>
            )
          })}
        </div>
      )}
    </div>
  )
}
