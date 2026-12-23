/**
 * Three-way merge of JSON values (the draft blueprint between two devices).
 *
 * `base` is the copy both sides started from (the last one this device synced),
 * `local` is this device's, `remote` is the server's. A change made on only one
 * side is kept; a value changed differently on both sides is a conflict, and
 * this device's (the edit being made right now) wins; its path is reported.
 *
 * Objects merge key by key. Lists merge item by item when their items can be
 * told apart (strings and numbers by value, objects by `key` or by content):
 * items added on either side are kept, items removed on either side go, and
 * items that stayed merge recursively. Lists whose items can't be told apart
 * (duplicates) are treated as one value.
 */

export type MergeResult = { value: unknown; conflicts: string[] }

type Obj = Record<string, unknown>

function isObj(v: unknown): v is Obj {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}

// JSON with object keys sorted, so equal values compare equal. Memoised per
// merge: the walk compares the same subtrees again on its way down.
let memo = new WeakMap<object, string>()

function stable(v: unknown): string {
  if (typeof v !== 'object' || v === null) return JSON.stringify(v) ?? 'undefined'
  const cached = memo.get(v)
  if (cached !== undefined) return cached
  const out = Array.isArray(v)
    ? `[${v.map(stable).join(',')}]`
    : `{${Object.keys(v)
        .filter((k) => (v as Obj)[k] !== undefined)
        .sort()
        .map((k) => `${JSON.stringify(k)}:${stable((v as Obj)[k])}`)
        .join(',')}}`
  memo.set(v, out)
  return out
}

const same = (a: unknown, b: unknown) => a === b || stable(a) === stable(b)

function identity(item: unknown): string {
  if (typeof item === 'string') return `s:${item}`
  if (typeof item === 'number' || typeof item === 'boolean') return `p:${String(item)}`
  if (isObj(item) && typeof item.key === 'string' && item.key) return `k:${item.key}`
  return `j:${stable(item)}`
}

function indexed(list: unknown[]): Map<string, unknown> | null {
  const map = new Map<string, unknown>()
  for (const item of list) {
    const id = identity(item)
    if (map.has(id)) return null // duplicates: can't tell items apart
    map.set(id, item)
  }
  return map
}

/** Did `list` keep the shared items in the same relative order as `base`? */
function sameOrder(base: string[], list: string[]): boolean {
  const inList = new Set(list)
  const shared = new Set(base.filter((id) => inList.has(id)))
  const a = base.filter((id) => shared.has(id))
  const b = list.filter((id) => shared.has(id))
  return a.every((id, i) => id === b[i])
}

function mergeLists(base: unknown[], local: unknown[], remote: unknown[], path: string, conflicts: string[]): unknown[] {
  const B = indexed(base)
  const L = indexed(local)
  const R = indexed(remote)
  if (!B || !L || !R) {
    if (!same(local, remote)) conflicts.push(path)
    return local
  }
  const bIds = [...B.keys()]
  const lIds = [...L.keys()]
  const rIds = [...R.keys()]
  // Kept if on both sides, or added on one; gone if removed on either.
  // (Only called with ids from L or R.)
  const keep = (id: string) => (L.has(id) && R.has(id)) || !B.has(id)
  // Take this device's order if it reordered; otherwise the server's.
  const primary = sameOrder(bIds, lIds) ? rIds : lIds
  const secondary = primary === rIds ? lIds : rIds
  const order = primary.filter(keep)
  const placed = new Set(order)
  for (const id of secondary) if (keep(id) && !placed.has(id)) order.push(id)
  return order.map((id) => {
    const inL = L.has(id)
    const inR = R.has(id)
    if (inL && inR) return walk(B.get(id), L.get(id), R.get(id), `${path}[${id.slice(2)}]`, conflicts)
    return inL ? L.get(id) : R.get(id)
  })
}

function walk(base: unknown, local: unknown, remote: unknown, path: string, conflicts: string[]): unknown {
  if (same(local, remote)) return local
  if (same(local, base)) return remote
  if (same(remote, base)) return local
  if (isObj(local) && isObj(remote)) {
    const b = isObj(base) ? base : {}
    const out: Obj = {}
    for (const key of new Set([...Object.keys(remote), ...Object.keys(local)])) {
      const value = walk(b[key], local[key], remote[key], path ? `${path}.${key}` : key, conflicts)
      if (value !== undefined) out[key] = value
    }
    return out
  }
  if (Array.isArray(local) && Array.isArray(remote)) {
    return mergeLists(Array.isArray(base) ? base : [], local, remote, path, conflicts)
  }
  conflicts.push(path || '(everything)')
  return local
}

export function merge3(base: unknown, local: unknown, remote: unknown): MergeResult {
  memo = new WeakMap()
  const conflicts: string[] = []
  const value = walk(base, local, remote, '', conflicts)
  return { value, conflicts }
}
