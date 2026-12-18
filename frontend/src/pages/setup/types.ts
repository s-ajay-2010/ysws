// Shapes returned by /api/v1/setup (apps/program/views.py).

export type FieldKind =
  | 'str'
  | 'slug'
  | 'email'
  | 'url'
  | 'url_or_path'
  | 'origin_list'
  | 'int'
  | 'float'
  | 'ratio'
  | 'date'
  | 'list'
  | 'ext_list'
  | 'bool'
  | 'choice'

export type FieldValue = string | number | boolean | string[] | null

export type SetupField = {
  key: string
  section: string
  kind: FieldKind
  label: string
  help: string
  secret: boolean
  choices: string[]
  env: string
  source: 'setup' | 'default'
  value: FieldValue
  is_set?: boolean
}

export type ChecklistItem = {
  key: string
  label: string
  done: boolean
  required: boolean
  section: string
}

export type SetupData = {
  sections: { key: string; label: string }[]
  fields: SetupField[]
  links: Record<string, string>
  checklist: ChecklistItem[]
  shop: { open: boolean; enabled_by_env: boolean; items: number; active_items: number }
}

export type SetupStatus = {
  can_edit: boolean
  admin_exists: boolean
  unlocked: boolean
  signed_in: boolean
  signin_ready: boolean
}

export type AdminShopItem = {
  id: number
  name: string
  description: string
  price: number
  hours_equivalent: string
  stock: number
  image: string | null
  is_active: boolean
  order_count: number
}
