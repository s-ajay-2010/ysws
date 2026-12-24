/**
 * Project eligibility engine: a pure function, language data in, verdict out
 * (port of `apps/projects/checks.py`). Every rule is optional:
 *
 * * language share: LANG_REQUIRED must reach LANG_MIN_RATIO of the code;
 * * capped languages: LANG_CAPPED at most LANG_CAPPED_MAX_RATIO;
 * * source files: MIN_SOURCE_FILES ending in SOURCE_EXTENSIONS;
 * * minimum time: MIN_SHIP_HOURS of Hackatime time.
 *
 * `pass`: eligible; `fail`: held at needs_checkpoint; `inconclusive`: a
 * language rule is set but there's no language data, so a reviewer decides.
 */
import type { Config } from "../config.js";

export type CheckStatus = "pass" | "fail" | "inconclusive";
export interface CheckInput { languages: Record<string, number>; filePaths: string[] | null; totalSeconds: number | null }
export interface CheckResult { status: CheckStatus; reasons: string[]; metrics: Record<string, number> }

const norm = (names: string[]) => new Set(names.map((n) => n.trim().toLowerCase()).filter(Boolean));
const label = (names: string[]) => [...names].sort().join("/") || "on-topic languages";
const pct = (v: number, digits: number) => `${(v * 100).toFixed(digits)}%`;

export function evaluate(data: CheckInput, rules: Config["rules"]): CheckResult {
  const ignored = norm(rules.ignoreLangs);
  const weights = new Map<string, number>();
  for (const [name, amount] of Object.entries(data.languages ?? {})) {
    const key = name.trim().toLowerCase();
    if (!key || ignored.has(key) || !Number.isFinite(amount)) continue;
    weights.set(key, (weights.get(key) ?? 0) + Math.max(amount, 0));
  }
  const required = norm(rules.langRequired);
  const capped = norm(rules.langCapped);
  let total = 0;
  let onTopic = 0;
  let cappedAmount = 0;
  for (const [k, v] of weights) {
    total += v;
    if (required.has(k)) onTopic += v;
    if (capped.has(k)) cappedAmount += v;
  }
  const metrics: Record<string, number> = {
    total,
    language_ratio: total ? onTopic / total : 0,
    capped_ratio: total ? cappedAmount / total : 0,
  };
  const exts = rules.sourceExtensions.map((e) => e.toLowerCase());
  if (data.filePaths !== null) {
    metrics.total_files = data.filePaths.length;
    if (exts.length) metrics.source_files = data.filePaths.filter((p) => exts.some((e) => p.toLowerCase().endsWith(e))).length;
  }

  const usesLanguages = (required.size > 0 && rules.langMinRatio > 0) || (capped.size > 0 && rules.langCappedMaxRatio < 1);
  const reasons: string[] = [];
  let inconclusive = false;
  if (usesLanguages) {
    if (total <= 0) inconclusive = true;
    else {
      if (required.size && rules.langMinRatio > 0 && onTopic / total < rules.langMinRatio) {
        reasons.push(`${label(rules.langRequired)} is ${pct(onTopic / total, 1)} of the code; ${pct(rules.langMinRatio, 0)} is required`);
      }
      if (capped.size && cappedAmount / total > rules.langCappedMaxRatio) {
        reasons.push(`${label(rules.langCapped)} is ${pct(cappedAmount / total, 1)} of the code; at most ${pct(rules.langCappedMaxRatio, 0)} allowed`);
      }
    }
  }
  const sourceFiles = metrics.source_files;
  if (rules.minSourceFiles && sourceFiles !== undefined && sourceFiles < rules.minSourceFiles) {
    reasons.push(`only ${sourceFiles} source files (${exts.join(", ")}) found (minimum ${rules.minSourceFiles})`);
  }
  if (rules.minShipHours && data.totalSeconds !== null && data.totalSeconds < rules.minShipHours * 3600) {
    reasons.push(`${(data.totalSeconds / 3600).toFixed(1)} hours logged; at least ${rules.minShipHours} are required`);
  }
  if (reasons.length) return { status: "fail", reasons, metrics };
  if (inconclusive) return { status: "inconclusive", reasons: ["no language data available"], metrics };
  return { status: "pass", reasons: [], metrics };
}
