import type { Rules } from './api'
import { percent } from './format'

/** The program's project rules in plain words, for people deciding what to build. */
export function describeRules(rules: Rules): string[] {
  const lines: string[] = []
  if (rules.lang_required.length && rules.lang_min_ratio > 0) {
    lines.push(`At least ${percent(rules.lang_min_ratio)} of your code is ${list(rules.lang_required)}.`)
  }
  if (rules.lang_capped.length && rules.lang_capped_max_ratio < 1) {
    lines.push(
      rules.lang_capped_max_ratio === 0
        ? `No ${list(rules.lang_capped)}.`
        : `At most ${percent(rules.lang_capped_max_ratio)} ${list(rules.lang_capped)}.`,
    )
  }
  if (rules.min_source_files > 0) {
    lines.push(`At least ${rules.min_source_files} ${rules.source_extensions.join(' / ')} files in the repo.`)
  }
  if (rules.min_ship_hours > 0) {
    lines.push(`At least ${rules.min_ship_hours} hours tracked in Hackatime.`)
  }
  if (rules.require_verification) {
    lines.push('Your Hack Club account is verified.')
  }
  if (rules.max_hours_per_project) {
    lines.push(`Up to ${rules.max_hours_per_project} hours per project are paid.`)
  }
  return lines
}

function list(items: string[]): string {
  if (items.length <= 1) return items.join('')
  return `${items.slice(0, -1).join(', ')} or ${items[items.length - 1]}`
}
