import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ImagePlus, Package, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { api } from '../../lib/api'
import { useToast } from '../../components/Toast'
import { Badge, Button, Card, EmptyState, ErrorNote, Field, inputClass, Spinner } from '../../components/ui'
import { fieldErrors, Toggle, useSaveSetup } from './form'
import type { AdminShopItem, SetupData } from './types'

type Form = { name: string; description: string; price: string; stock: string; is_active: boolean; image: File | null }
const blank: Form = { name: '', description: '', price: '', stock: '10', is_active: true, image: null }

function ItemEditor({ item, onDone }: { item: AdminShopItem | null; onDone: () => void }) {
  const client = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState<Form>(
    item
      ? { name: item.name, description: item.description, price: String(item.price), stock: String(item.stock), is_active: item.is_active, image: null }
      : blank,
  )
  const save = useMutation({
    mutationFn: () => {
      const body = new FormData()
      body.set('name', form.name)
      body.set('description', form.description)
      body.set('price', form.price)
      body.set('stock', form.stock)
      body.set('is_active', form.is_active ? 'true' : 'false')
      if (form.image) body.set('image', form.image)
      return api<AdminShopItem>(item ? `setup/shop-items/${item.id}` : 'setup/shop-items', {
        method: item ? 'PATCH' : 'POST',
        body,
      })
    },
    onSuccess: (saved) => {
      client.invalidateQueries({ queryKey: ['setup-shop-items'] })
      client.invalidateQueries({ queryKey: ['setup'] })
      client.invalidateQueries({ queryKey: ['shop-items'] })
      toast(`${item ? 'Saved' : 'Added'} ${saved.name}.`)
      onDone()
    },
  })
  const errors = fieldErrors(save.error)
  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }))
  return (
    <form
      className="grid gap-4 rounded-2xl bg-stone-50 p-5 ring-1 ring-stone-200 sm:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
    >
      <Field label="Name" error={errors.name}>
        <input className={inputClass} required value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="Sticker sheet" />
      </Field>
      <div className="grid grid-cols-2 gap-4">
        <Field label="Price" error={errors.price}>
          <input className={inputClass} required type="number" min={1} value={form.price} onChange={(e) => set({ price: e.target.value })} />
        </Field>
        <Field label="Stock" error={errors.stock}>
          <input className={inputClass} required type="number" min={0} value={form.stock} onChange={(e) => set({ stock: e.target.value })} />
        </Field>
      </div>
      <div className="sm:col-span-2">
        <Field label="Description" error={errors.description}>
          <textarea className={inputClass} rows={2} value={form.description} onChange={(e) => set({ description: e.target.value })} />
        </Field>
      </div>
      <Field label="Picture" error={errors.image} hint="PNG, JPEG, GIF or WebP.">
        <label className="flex cursor-pointer items-center gap-2 rounded-xl bg-white px-3.5 py-2.5 text-sm text-stone-600 ring-1 ring-stone-200 hover:bg-stone-50">
          <ImagePlus className="size-4" />
          <span className="truncate">{form.image?.name ?? (item?.image ? 'Replace picture' : 'Choose a file')}</span>
          <input type="file" accept="image/png,image/jpeg,image/gif,image/webp" className="sr-only" onChange={(e) => set({ image: e.target.files?.[0] ?? null })} />
        </label>
      </Field>
      <div className="flex items-end justify-between gap-4">
        <label className="flex items-center gap-3 text-sm font-medium">
          <Toggle checked={form.is_active} onChange={(v) => set({ is_active: v })} label="Visible in shop" />
          Visible in shop
        </label>
        <div className="flex gap-2">
          <Button type="button" variant="ghost" onClick={onDone}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            {item ? 'Save' : 'Add item'}
          </Button>
        </div>
      </div>
      {save.isError && !Object.keys(errors).length && (
        <div className="sm:col-span-2">
          <ErrorNote error={save.error} />
        </div>
      )}
    </form>
  )
}

export function ShopSection({ data }: { data: SetupData }) {
  const client = useQueryClient()
  const toast = useToast()
  const saveSetup = useSaveSetup()
  const symbol = String(data.fields.find((f) => f.key === 'currency_symbol')?.value ?? '')
  const items = useQuery({ queryKey: ['setup-shop-items'], queryFn: () => api<AdminShopItem[]>('setup/shop-items') })
  const [editing, setEditing] = useState<AdminShopItem | 'new' | null>(null)
  const remove = useMutation({
    mutationFn: (item: AdminShopItem) => api(`setup/shop-items/${item.id}`, { method: 'DELETE' }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['setup-shop-items'] })
      client.invalidateQueries({ queryKey: ['setup'] })
      toast('Deleted.')
    },
    onError: (error) => toast(error.message, 'error'),
  })

  return (
    <>
      <div className="mb-6">
        <h2 className="text-2xl font-bold tracking-tight">Shop</h2>
        <p className="mt-1 max-w-2xl text-stone-500">What participants spend their currency on. Orders show up in the admin panel to fulfil.</p>
      </div>
      <Card className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="font-semibold">Shop is {data.shop.open ? 'open' : 'closed'}</p>
          <p className="text-sm text-stone-500">
            {data.shop.enabled_by_env
              ? 'Participants can buy while it’s open. Close it any time.'
              : 'ENABLE_SHOP is off on the server, so it stays closed whatever this says.'}
          </p>
        </div>
        <Toggle
          checked={data.shop.open}
          label="Shop open"
          onChange={(open) => saveSetup.mutate({ shop_open: open }, { onSuccess: () => toast(open ? 'Shop opened.' : 'Shop closed.') })}
        />
      </Card>

      <Card>
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-semibold">Items</h3>
          {editing === null && (
            <Button size="sm" onClick={() => setEditing('new')}>
              <Plus className="size-4" /> Add item
            </Button>
          )}
        </div>
        {editing === 'new' && (
          <div className="mb-4">
            <ItemEditor item={null} onDone={() => setEditing(null)} />
          </div>
        )}
        {items.isPending ? (
          <Spinner />
        ) : items.isError ? (
          <ErrorNote error={items.error} />
        ) : !items.data.length && editing !== 'new' ? (
          <EmptyState icon={<Package className="size-6" />} title="No items yet">
            Add stickers, hardware, gift cards: anything you’ll ship to participants.
          </EmptyState>
        ) : (
          <ul className="divide-y divide-stone-100">
            {items.data.map((item) =>
              editing !== 'new' && editing?.id === item.id ? (
                <li key={item.id} className="py-3">
                  <ItemEditor item={item} onDone={() => setEditing(null)} />
                </li>
              ) : (
                <li key={item.id} className="flex items-center gap-4 py-3">
                  <div className="grid size-12 shrink-0 place-items-center overflow-hidden rounded-xl bg-stone-100">
                    {item.image ? <img src={item.image} alt="" className="size-full object-cover" /> : <Package className="size-5 text-stone-400" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="flex items-center gap-2 font-medium">
                      {item.name} {!item.is_active && <Badge>Hidden</Badge>}
                    </p>
                    <p className="text-sm text-stone-500">
                      {item.price.toLocaleString()} {symbol} · {Number(item.hours_equivalent)} h of work · {item.stock} in stock
                      {item.order_count > 0 && ` · ${item.order_count} orders`}
                    </p>
                  </div>
                  <Button size="sm" variant="ghost" onClick={() => setEditing(item)} aria-label={`Edit ${item.name}`}>
                    <Pencil className="size-4" />
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={item.order_count > 0}
                    title={item.order_count > 0 ? 'Has orders: hide it instead' : 'Delete'}
                    onClick={() => window.confirm(`Delete ${item.name}?`) && remove.mutate(item)}
                    aria-label={`Delete ${item.name}`}
                  >
                    <Trash2 className="size-4" />
                  </Button>
                </li>
              ),
            )}
          </ul>
        )}
      </Card>
    </>
  )
}
