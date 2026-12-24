// Starting points for a new backend: the defaults with a few choices made for
// a common kind of program. Everything stays editable in the steps.
import type { Blueprint } from './blueprint'

export type Preset = { key: string; name: string; text: string; apply: (bp: Blueprint) => void }

export const PRESETS: Preset[] = [
  {
    key: 'blank',
    name: 'Start from scratch',
    text: 'The defaults: 5 tokens an hour, a fraud check and two review passes, a shop.',
    apply: () => {},
  },
  {
    key: 'game',
    name: 'Game jam',
    text: 'Games with a playable build, a first-ship bonus, and at least 5 hours a ship.',
    apply: (bp) => {
      bp.program.track = 'game'
      bp.program.tagline = 'Make a game, get a game.'
      bp.rules.min_ship_hours = 5
      bp.multipliers.first_ship.enabled = true
      bp.payouts.blocks = [{ type: 'first_ship' }]
      bp.ship_fields = [
        { key: 'build_url', label: 'Playable build', type: 'url', required: true, help: 'itch.io, a web build, or a download link.', options: [] },
        { key: 'engine', label: 'Engine', type: 'select', required: false, help: '', options: ['Godot', 'Unity', 'Unreal', 'Other'] },
      ]
    },
  },
  {
    key: 'hardware',
    name: 'Hardware',
    text: 'Physical builds: photos and a parts list on every ship, hours capped per project.',
    apply: (bp) => {
      bp.program.track = 'hardware'
      bp.program.tagline = 'Build a thing, we ship you parts.'
      bp.currency.max_hours = 40
      bp.fraud.max_hours_per_source_file = 40
      bp.ship_fields = [
        { key: 'photos', label: 'Photos of the build', type: 'url', required: true, help: 'A link to an album or folder of photos.', options: [] },
        { key: 'parts', label: 'Parts list', type: 'long_text', required: true, help: 'What you used, with links.', options: [] },
      ]
    },
  },
  {
    key: 'web',
    name: 'Websites',
    text: 'Sites and web apps: a live demo is required, quality scores change the payout.',
    apply: (bp) => {
      bp.program.track = 'web'
      bp.program.tagline = 'Ship a site, get rewards.'
      bp.multipliers.quality.enabled = true
      bp.payouts.blocks = [{ type: 'quality' }]
      bp.ship_fields = [
        { key: 'live_url', label: 'Live site', type: 'url', required: true, help: 'Where reviewers can try it.', options: [] },
      ]
    },
  },
]
