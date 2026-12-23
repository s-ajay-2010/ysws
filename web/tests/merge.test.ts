import assert from 'node:assert/strict'
import { test } from 'node:test'
import { merge3 } from '../src/merge.ts'

const base = {
  program: { name: 'Pixel Forge', tagline: 'Ship it' },
  currency: { per_hour: 5 },
  reviews: { stages: ['fraud', 'first_pass', 'second_pass'], reviewers: ['U0A', 'U0B'] },
  ship_fields: [{ key: 'video', label: 'Demo video', required: false }],
  events: [{ name: 'Weekend', ship_multiplier: 2 }],
}
const clone = <T>(v: T): T => structuredClone(v)

test('edits to different fields on two devices are both kept', () => {
  const laptop = clone(base)
  laptop.program.name = 'Pixel Forge 2'
  const phone = clone(base)
  phone.currency.per_hour = 8
  const { value, conflicts } = merge3(base, laptop, phone) as { value: typeof base; conflicts: string[] }
  assert.equal(value.program.name, 'Pixel Forge 2')
  assert.equal(value.currency.per_hour, 8)
  assert.deepEqual(conflicts, [])
})

test('the same field changed on both: this device wins, and it is reported', () => {
  const laptop = clone(base)
  laptop.program.name = 'Laptop name'
  const phone = clone(base)
  phone.program.name = 'Phone name'
  const { value, conflicts } = merge3(base, laptop, phone) as { value: typeof base; conflicts: string[] }
  assert.equal(value.program.name, 'Laptop name')
  assert.deepEqual(conflicts, ['program.name'])
})

test('list items added and removed on either side merge', () => {
  const laptop = clone(base)
  laptop.reviews.reviewers.push('U0C')
  laptop.ship_fields.push({ key: 'team', label: 'Team size', required: true })
  const phone = clone(base)
  phone.reviews.reviewers = phone.reviews.reviewers.filter((r) => r !== 'U0A').concat('U0D')
  phone.ship_fields[0].required = true
  const { value, conflicts } = merge3(base, laptop, phone) as { value: typeof base; conflicts: string[] }
  assert.deepEqual(value.reviews.reviewers, ['U0B', 'U0D', 'U0C'])
  assert.deepEqual(
    value.ship_fields.map((f) => [f.key, f.required]),
    [['video', true], ['team', true]],
  )
  assert.deepEqual(conflicts, [])
})

test('a reorder on one side and an addition on the other', () => {
  const laptop = clone(base)
  laptop.reviews.stages = ['first_pass', 'fraud', 'second_pass']
  const phone = clone(base)
  phone.reviews.stages.push('final')
  const { value } = merge3(base, laptop, phone) as { value: typeof base }
  assert.deepEqual(value.reviews.stages, ['first_pass', 'fraud', 'second_pass', 'final'])
})

test('an item edited on one side without a key still merges by content', () => {
  const laptop = clone(base)
  laptop.events[0].ship_multiplier = 3
  const phone = clone(base)
  phone.program.tagline = 'New tagline'
  const { value } = merge3(base, laptop, phone) as { value: typeof base }
  assert.deepEqual(value.events, [{ name: 'Weekend', ship_multiplier: 3 }])
  assert.equal(value.program.tagline, 'New tagline')
})

test('no shared starting point: differences are conflicts, this device wins', () => {
  const { value, conflicts } = merge3(undefined, { a: 1, b: 2 }, { a: 1, b: 3, c: 4 })
  assert.deepEqual(value, { a: 1, b: 2, c: 4 })
  assert.deepEqual(conflicts, ['b'])
})
