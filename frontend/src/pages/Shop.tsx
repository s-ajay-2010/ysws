import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Gift, Lock, Minus, Plus, ShoppingBag } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Modal } from '../components/Modal'
import { useToast } from '../components/Toast'
import { Badge, Button, ButtonLink, Card, EmptyState, ErrorNote, PageHeader, Spinner } from '../components/ui'
import { api, loginUrl, type Order, type Page, type ShopItem } from '../lib/api'
import { useRefreshSession, useSession } from '../lib/session'

const MAX_QUANTITY = 10

function BuyDialog({ item, onClose }: { item: ShopItem; onClose: () => void }) {
  const { program, user } = useSession()
  const [quantity, setQuantity] = useState(1)
  // One key per dialog: a double click or a retry can't buy twice.
  const [key] = useState(() => crypto.randomUUID())
  const client = useQueryClient()
  const refresh = useRefreshSession()
  const toast = useToast()
  const navigate = useNavigate()
  const balance = user?.balance ?? 0
  const total = item.price * quantity
  const maxQuantity = Math.min(MAX_QUANTITY, item.stock)
  const buy = useMutation({
    mutationFn: () =>
      api<Order>('shop/orders/', { method: 'POST', json: { item_id: item.id, quantity }, headers: { 'Idempotency-Key': key } }),
    onSuccess: () => {
      refresh()
      client.invalidateQueries({ queryKey: ['orders'] })
      client.invalidateQueries({ queryKey: ['shop-items'] })
      client.invalidateQueries({ queryKey: ['ledger'] })
      toast(`Ordered ${item.name}! We’ll get it to you soon.`)
      navigate('/orders')
    },
  })
  return (
    <Modal open onClose={onClose} title={`Get ${item.name}`}>
      {item.image && <img src={item.image} alt="" className="mb-4 aspect-[16/9] w-full rounded-2xl object-cover" />}
      {item.description && <p className="mb-4 text-stone-600">{item.description}</p>}
      <div className="flex items-center justify-between rounded-2xl bg-stone-50 p-4">
        <span className="text-sm font-medium">Quantity</span>
        <div className="flex items-center gap-3">
          <button
            className="grid size-8 place-items-center rounded-full ring-1 ring-stone-200 hover:bg-white disabled:opacity-40"
            onClick={() => setQuantity((q) => q - 1)}
            disabled={quantity <= 1}
            aria-label="Fewer"
          >
            <Minus className="size-4" />
          </button>
          <span className="w-6 text-center font-semibold tabular-nums">{quantity}</span>
          <button
            className="grid size-8 place-items-center rounded-full ring-1 ring-stone-200 hover:bg-white disabled:opacity-40"
            onClick={() => setQuantity((q) => q + 1)}
            disabled={quantity >= maxQuantity}
            aria-label="More"
          >
            <Plus className="size-4" />
          </button>
        </div>
      </div>
      <dl className="mt-4 space-y-1 text-sm">
        <div className="flex justify-between">
          <dt className="text-stone-500">Total</dt>
          <dd className="font-semibold tabular-nums">
            {total.toLocaleString()} {program.currency_symbol}
          </dd>
        </div>
        <div className="flex justify-between">
          <dt className="text-stone-500">Balance after</dt>
          <dd className={`tabular-nums ${balance - total < 0 ? 'font-semibold text-red-600' : ''}`}>
            {(balance - total).toLocaleString()} {program.currency_symbol}
          </dd>
        </div>
      </dl>
      <div className="mt-4">
        <ErrorNote error={buy.error} />
      </div>
      <div className="mt-6 flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button onClick={() => buy.mutate()} loading={buy.isPending} disabled={balance < total}>
          {balance < total ? `Need ${(total - balance).toLocaleString()} more ${program.currency_symbol}` : 'Place order'}
        </Button>
      </div>
    </Modal>
  )
}

export default function Shop() {
  const { program, user, shop_open, rules } = useSession()
  const [buying, setBuying] = useState<ShopItem | null>(null)
  const items = useQuery({ queryKey: ['shop-items'], queryFn: () => api<Page<ShopItem>>('shop/items/') })

  return (
    <div>
      <PageHeader
        title="Shop"
        subtitle={`Spend the ${program.currency_name} you earned. Every hour of approved work is ${rules.currency_per_hour} ${program.currency_symbol}.`}
      />
      {!shop_open && (
        <Card className="mb-8 flex items-center gap-3 bg-stone-900 text-white ring-0">
          <Lock className="size-5 shrink-0 text-orange-400" />
          <p>The shop isn’t open yet. Keep shipping. Your {program.currency_name} will be waiting.</p>
        </Card>
      )}
      {items.isPending ? (
        <Spinner label="Loading prizes…" />
      ) : items.isError ? (
        <ErrorNote error={items.error} />
      ) : !items.data.results.length ? (
        <EmptyState icon={<Gift className="size-6" />} title="No prizes yet">
          The organisers are still stocking the shop. Check back soon!
        </EmptyState>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {items.data.results.map((item) => {
            const affordable = (user?.balance ?? 0) >= item.price
            const soldOut = item.stock <= 0
            return (
              <Card key={item.id} className="flex flex-col overflow-hidden p-0">
                <div className="relative aspect-[4/3] bg-gradient-to-br from-stone-100 to-stone-200">
                  {item.image ? (
                    <img src={item.image} alt="" className="size-full object-cover" />
                  ) : (
                    <div className="grid size-full place-items-center text-stone-300">
                      <ShoppingBag className="size-10" />
                    </div>
                  )}
                  {soldOut ? (
                    <span className="absolute top-3 left-3">
                      <Badge tone="red">Sold out</Badge>
                    </span>
                  ) : (
                    item.stock <= 5 && (
                      <span className="absolute top-3 left-3">
                        <Badge tone="amber">Only {item.stock} left</Badge>
                      </span>
                    )
                  )}
                </div>
                <div className="flex flex-1 flex-col p-5">
                  <h3 className="font-semibold">{item.name}</h3>
                  {item.description && <p className="mt-1 line-clamp-3 text-sm text-stone-500">{item.description}</p>}
                  <div className="mt-auto flex items-end justify-between pt-5">
                    <div>
                      <p className="text-2xl font-bold tabular-nums">
                        {item.price.toLocaleString()} <span className="text-base font-semibold text-stone-500">{program.currency_symbol}</span>
                      </p>
                      {Number(item.hours_equivalent) > 0 && (
                        <p className="text-xs text-stone-400">≈ {Number(item.hours_equivalent)} hours of work</p>
                      )}
                    </div>
                    {!user ? (
                      <ButtonLink href={loginUrl('/app/shop')} variant="secondary" size="sm">
                        Sign in
                      </ButtonLink>
                    ) : (
                      <Button
                        size="sm"
                        variant={affordable ? 'primary' : 'secondary'}
                        disabled={!shop_open || soldOut}
                        onClick={() => setBuying(item)}
                      >
                        {affordable ? 'Get it' : 'View'}
                      </Button>
                    )}
                  </div>
                  {user && !affordable && !soldOut && (
                    <div className="mt-3">
                      <div className="h-1.5 overflow-hidden rounded-full bg-stone-100">
                        <div className="h-full rounded-full bg-orange-500" style={{ width: `${Math.min(100, (user.balance / item.price) * 100)}%` }} />
                      </div>
                      <p className="mt-1 text-xs text-stone-500">
                        {(item.price - user.balance).toLocaleString()} {program.currency_symbol} to go
                      </p>
                    </div>
                  )}
                </div>
              </Card>
            )
          })}
        </div>
      )}
      {buying && <BuyDialog item={buying} onClose={() => setBuying(null)} />}
    </div>
  )
}
