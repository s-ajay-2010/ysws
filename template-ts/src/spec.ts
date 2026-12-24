/**
 * The program's blueprint: `ysws.json` at the project root.
 *
 * Same file, same shape and same defaults as the Django backend
 * (`template/config/spec.py`): the YSWS builder writes it, organizers may edit
 * it by hand. Everything is validated at boot; a bad file stops the process
 * with every problem listed.
 */
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

export const STAGES = ["fraud", "first_pass", "second_pass"] as const;
const PASS_STAGES = ["first_pass", "second_pass"];
const BUILTIN_STAGES: Record<string, [string, "check" | "review"]> = {
  fraud: ["Fraud check", "check"],
  first_pass: ["First pass", "review"],
  second_pass: ["Second pass", "review"],
};
const MAX_STAGES = 8;
export const FIELD_TYPES = ["text", "long_text", "url", "number", "checkbox", "select"] as const;
const MAX_FIELDS = 20;
const BLOCK_TYPES = ["quality", "first_ship", "streak", "events", "bonus", "cap"] as const;
const DEFAULT_BLOCKS = [{ type: "quality" }, { type: "first_ship" }, { type: "streak" }, { type: "events" }];
const KEY_RE = /^[a-z][a-z0-9_]{1,30}$/;
export const SLACK_ID_RE = /^[UW][A-Z0-9]{2,30}$/;
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export interface StageSpec { key: string; label: string; kind: "check" | "review"; admins_only: boolean }
export interface ShipField {
  key: string;
  label: string;
  type: (typeof FIELD_TYPES)[number];
  required: boolean;
  help: string;
  options: string[];
}
export interface PayoutBlock { type: (typeof BLOCK_TYPES)[number]; amount: number; max: number; label: string; when: "always" | "first_ship" }
export interface EventSpec { name: string; starts_at: Date; ends_at: Date; ship_multiplier: number; reviewer_multiplier: number }

export interface Spec {
  reviews: {
    mode: "ari" | "own";
    stages: string[];
    stage_specs: StageSpec[];
    claim_minutes: number;
    draft_minutes: number;
    require_nda: boolean;
    reviewers: string[] | null;
  };
  reviewer_pay: { enabled: boolean; per_review: number };
  multipliers: {
    quality: { enabled: boolean; min: number; max: number; default: number };
    first_ship: { enabled: boolean; multiplier: number };
    streak: { enabled: boolean; step: number; max: number };
    events: boolean;
  };
  events: EventSpec[];
  fraud: { max_hours_per_day: number; max_hours_per_source_file: number; flag_untrusted_hackatime: boolean; flag_shared_repos: boolean };
  modules: { shop: boolean; slack: boolean; airtable: boolean };
  ship_fields: ShipField[];
  payout_blocks: PayoutBlock[];
  env: Record<string, string>;
}

export class SpecError extends Error {
  constructor(public readonly errors: string[]) {
    super("ysws.json:\n  - " + errors.join("\n  - "));
  }
}

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);

function num(errors: string[], where: string, value: unknown, dflt: number, opts: { lo?: number; hi?: number; integer?: boolean } = {}): number {
  if (value === undefined || value === null) return dflt;
  if (typeof value !== "number" || !Number.isFinite(value)) {
    errors.push(`${where}: must be a number`);
    return dflt;
  }
  if (opts.integer && !Number.isInteger(value)) {
    errors.push(`${where}: must be a whole number`);
    return dflt;
  }
  if (opts.lo !== undefined && value < opts.lo) errors.push(`${where}: must be at least ${opts.lo}`);
  if (opts.hi !== undefined && value > opts.hi) errors.push(`${where}: must be at most ${opts.hi}`);
  return value;
}

function bool(errors: string[], where: string, value: unknown, dflt: boolean): boolean {
  if (value === undefined || value === null) return dflt;
  if (typeof value !== "boolean") {
    errors.push(`${where}: must be true or false`);
    return dflt;
  }
  return value;
}

function section(errors: string[], data: Obj, key: string): Obj {
  const value = data[key] ?? {};
  if (!isObj(value)) {
    errors.push(`${key}: must be an object`);
    return {};
  }
  return value;
}

const text = (value: unknown, limit: number): string => String(value ?? "").trim().slice(0, limit);

function when(errors: string[], where: string, value: unknown): Date | null {
  const raw = String(value ?? "");
  // An ISO date-time; one without a zone is taken as UTC, like the Django side.
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/i.test(raw);
  const parsed = /^\d{4}-\d{2}-\d{2}/.test(raw) ? new Date(hasZone || raw.length <= 10 ? raw : `${raw}Z`) : new Date(NaN);
  if (Number.isNaN(parsed.getTime())) {
    errors.push(`${where}: must be an ISO date-time like 2026-07-01T00:00:00Z`);
    return null;
  }
  return parsed;
}

function parseStages(errors: string[], raw: unknown): StageSpec[] {
  let items: unknown[];
  if (!Array.isArray(raw) || raw.length === 0) {
    errors.push("reviews.stages: must be a non-empty list");
    items = [...STAGES];
  } else items = raw;
  if (items.length > MAX_STAGES) errors.push(`reviews.stages: at most ${MAX_STAGES} stages`);
  const out: StageSpec[] = [];
  items.slice(0, MAX_STAGES).forEach((item, i) => {
    const where = `reviews.stages[${i}]`;
    if (typeof item === "string") {
      const builtin = BUILTIN_STAGES[item];
      if (!builtin) return void errors.push(`reviews.stages: unknown stage(s) ${item}`);
      out.push({ key: item, label: builtin[0], kind: builtin[1], admins_only: false });
      return;
    }
    if (!isObj(item)) return void errors.push(`${where}: must be a stage name or an object`);
    const key = String(item.key ?? "");
    const builtin = BUILTIN_STAGES[key];
    if (builtin) {
      out.push({ key, label: text(item.label, 40) || builtin[0], kind: builtin[1], admins_only: false });
      return;
    }
    if (!KEY_RE.test(key)) return void errors.push(`${where}.key: lower-case letters, digits and _ (2-31 chars)`);
    const label = text(item.label, 40);
    if (!label) errors.push(`${where}.label: give the stage a name`);
    let kind = item.kind ?? "review";
    if (kind !== "check" && kind !== "review") {
      errors.push(`${where}.kind: must be 'check' or 'review'`);
      kind = "review";
    }
    out.push({ key, label: label || key, kind: kind as "check" | "review", admins_only: bool(errors, `${where}.admins_only`, item.admins_only, false) });
  });
  if (new Set(out.map((s) => s.key)).size !== out.length) errors.push("reviews.stages: must be a list without repeats");
  return out;
}

function parseFields(errors: string[], raw: unknown): ShipField[] {
  if (!Array.isArray(raw)) {
    errors.push("ship_fields: must be a list");
    return [];
  }
  if (raw.length > MAX_FIELDS) errors.push(`ship_fields: at most ${MAX_FIELDS} fields`);
  const out: ShipField[] = [];
  raw.slice(0, MAX_FIELDS).forEach((item, i) => {
    const where = `ship_fields[${i}]`;
    if (!isObj(item)) return void errors.push(`${where}: must be an object`);
    const key = String(item.key ?? "");
    if (!KEY_RE.test(key)) return void errors.push(`${where}.key: lower-case letters, digits and _ (2-31 chars)`);
    const label = text(item.label, 80);
    if (!label) errors.push(`${where}.label: give the field a question`);
    let type = (item.type ?? "text") as ShipField["type"];
    if (!FIELD_TYPES.includes(type)) {
      errors.push(`${where}.type: one of ${FIELD_TYPES.join(", ")}`);
      type = "text";
    }
    let options: string[] = [];
    if (type === "select") {
      const rawOptions = Array.isArray(item.options) ? item.options : [];
      options = [...new Set(rawOptions.map((o) => text(o, 80)).filter(Boolean))];
      if (options.length < 1 || options.length > 30) errors.push(`${where}.options: a dropdown needs 1 to 30 choices`);
    }
    out.push({ key, label: label || key, type, required: bool(errors, `${where}.required`, item.required, false), help: text(item.help, 200), options });
  });
  if (new Set(out.map((f) => f.key)).size !== out.length) errors.push("ship_fields: two fields share a key");
  return out;
}

function parseBlocks(errors: string[], raw: unknown): PayoutBlock[] {
  let items: unknown[];
  if (!Array.isArray(raw)) {
    errors.push("payouts.blocks: must be a list");
    items = [...DEFAULT_BLOCKS];
  } else items = raw;
  if (items.length > 20) errors.push("payouts.blocks: at most 20 blocks");
  const out: PayoutBlock[] = [];
  const seen = new Set<string>();
  const base = { amount: 0, max: 0, label: "", when: "always" as const };
  items.slice(0, 20).forEach((item, i) => {
    const where = `payouts.blocks[${i}]`;
    const type = isObj(item) ? item.type : undefined;
    if (!BLOCK_TYPES.includes(type as PayoutBlock["type"]) || !isObj(item)) return void errors.push(`${where}.type: one of ${BLOCK_TYPES.join(", ")}`);
    if (type === "quality" || type === "first_ship" || type === "streak" || type === "events") {
      if (seen.has(type)) errors.push(`${where}: ${type} can only appear once`);
      seen.add(type);
      out.push({ ...base, type });
    } else if (type === "bonus") {
      if (item.amount === undefined || item.amount === null) return void errors.push(`${where}.amount: must be at least 1`);
      let w = item.when ?? "always";
      if (w !== "always" && w !== "first_ship") {
        errors.push(`${where}.when: 'always' or 'first_ship'`);
        w = "always";
      }
      out.push({ ...base, type: "bonus", amount: num(errors, `${where}.amount`, item.amount, 0, { lo: 1, hi: 100_000, integer: true }), label: text(item.label, 60) || "Bonus", when: w as "always" | "first_ship" });
    } else {
      if (item.max === undefined || item.max === null) return void errors.push(`${where}.max: must be at least 1`);
      out.push({ ...base, type: "cap", max: num(errors, `${where}.max`, item.max, 0, { lo: 1, hi: 10_000_000, integer: true }), label: text(item.label, 60) || "Payout cap" });
    }
  });
  return out;
}

function parseReviewers(errors: string[], value: unknown): string[] | null {
  if (value === undefined || value === null) return null;
  if (!Array.isArray(value)) {
    errors.push("reviews.reviewers: must be a list of Slack IDs or emails");
    return [];
  }
  const out: string[] = [];
  for (const item of value) {
    let t = typeof item === "string" ? item.trim() : "";
    if (EMAIL_RE.test(t)) t = t.toLowerCase();
    else if (!SLACK_ID_RE.test(t)) {
      errors.push(`reviews.reviewers: '${String(item).slice(0, 60)}' isn't a Slack ID or an email`);
      continue;
    }
    if (!out.includes(t)) out.push(t);
  }
  if (out.length > 500) errors.push("reviews.reviewers: at most 500");
  return out;
}

/** Validate a decoded `ysws.json`; throws `SpecError` listing every problem. */
export function parseSpec(data: unknown): Spec {
  const errors: string[] = [];
  if (!isObj(data)) throw new SpecError(["the file must hold a JSON object"]);

  const r = section(errors, data, "reviews");
  let mode = r.mode ?? "ari";
  if (mode !== "ari" && mode !== "own") {
    errors.push("reviews.mode: must be 'ari' or 'own'");
    mode = "ari";
  }
  const stageSpecs = parseStages(errors, r.stages ?? [...STAGES]);
  const stages = stageSpecs.map((s) => s.key);
  if (mode === "own" && !PASS_STAGES.every((k) => stages.includes(k))) errors.push("reviews.stages: own reviews need both first_pass and second_pass");
  const reviewers = parseReviewers(errors, r.reviewers);
  const reviews: Spec["reviews"] = {
    mode: mode as "ari" | "own",
    stages,
    stage_specs: stageSpecs,
    claim_minutes: num(errors, "reviews.claim_minutes", r.claim_minutes, 60, { lo: 5, hi: 14 * 24 * 60, integer: true }),
    draft_minutes: num(errors, "reviews.draft_minutes", r.draft_minutes, 24 * 60, { lo: 0, hi: 30 * 24 * 60, integer: true }),
    require_nda: bool(errors, "reviews.require_nda", r.require_nda, false),
    reviewers,
  };
  const needed = stageSpecs.filter((s) => s.kind === "review").length;
  if (mode === "own" && reviewers !== null && reviewers.length < needed) {
    errors.push(
      `reviews.reviewers: ${needed} review stages need at least ${needed} reviewers ` +
        `(each review stage is done by a different person); ${reviewers.length} listed`,
    );
  }

  const p = section(errors, data, "reviewer_pay");
  const reviewer_pay = {
    enabled: bool(errors, "reviewer_pay.enabled", p.enabled, false),
    per_review: num(errors, "reviewer_pay.per_review", p.per_review, 0, { lo: 0, hi: 100_000, integer: true }),
  };

  const m = section(errors, data, "multipliers");
  const q = isObj(m.quality) ? m.quality : {};
  const f = isObj(m.first_ship) ? m.first_ship : {};
  const s = isObj(m.streak) ? m.streak : {};
  const quality = {
    enabled: bool(errors, "multipliers.quality.enabled", q.enabled, false),
    min: num(errors, "multipliers.quality.min", q.min, 0.5, { lo: 0, hi: 10 }),
    max: num(errors, "multipliers.quality.max", q.max, 2.0, { lo: 0, hi: 10 }),
    default: num(errors, "multipliers.quality.default", q.default, 1.0, { lo: 0, hi: 10 }),
  };
  if (quality.min > quality.max) errors.push("multipliers.quality: min can't be above max");
  else if (!(quality.min <= quality.default && quality.default <= quality.max)) errors.push("multipliers.quality.default: must be between min and max");
  const multipliers: Spec["multipliers"] = {
    quality,
    first_ship: {
      enabled: bool(errors, "multipliers.first_ship.enabled", f.enabled, false),
      multiplier: num(errors, "multipliers.first_ship.multiplier", f.multiplier, 1.5, { lo: 0, hi: 10 }),
    },
    streak: {
      enabled: bool(errors, "multipliers.streak.enabled", s.enabled, false),
      step: num(errors, "multipliers.streak.step", s.step, 0.1, { lo: 0, hi: 5 }),
      max: num(errors, "multipliers.streak.max", s.max, 1.5, { lo: 1, hi: 10 }),
    },
    events: bool(errors, "multipliers.events", m.events, false),
  };

  const events: EventSpec[] = [];
  let rawEvents = data.events ?? [];
  if (!Array.isArray(rawEvents)) {
    errors.push("events: must be a list");
    rawEvents = [];
  }
  (rawEvents as unknown[]).forEach((e, i) => {
    const where = `events[${i}]`;
    if (!isObj(e) || !String(e.name ?? "").trim()) return void errors.push(`${where}: needs a name`);
    const starts = when(errors, `${where}.starts_at`, e.starts_at);
    const ends = when(errors, `${where}.ends_at`, e.ends_at);
    if (starts && ends && ends <= starts) errors.push(`${where}: must end after it starts`);
    if (starts && ends) {
      events.push({
        name: String(e.name).trim().slice(0, 120),
        starts_at: starts,
        ends_at: ends,
        ship_multiplier: num(errors, `${where}.ship_multiplier`, e.ship_multiplier, 1.0, { lo: 0, hi: 10 }),
        reviewer_multiplier: num(errors, `${where}.reviewer_multiplier`, e.reviewer_multiplier, 1.0, { lo: 0, hi: 10 }),
      });
    }
  });

  const fr = section(errors, data, "fraud");
  const fraud = {
    max_hours_per_day: num(errors, "fraud.max_hours_per_day", fr.max_hours_per_day, 14.0, { lo: 1, hi: 24 }),
    max_hours_per_source_file: num(errors, "fraud.max_hours_per_source_file", fr.max_hours_per_source_file, 10.0, { lo: 0.1, hi: 1000 }),
    flag_untrusted_hackatime: bool(errors, "fraud.flag_untrusted_hackatime", fr.flag_untrusted_hackatime, true),
    flag_shared_repos: bool(errors, "fraud.flag_shared_repos", fr.flag_shared_repos, true),
  };

  const mo = section(errors, data, "modules");
  const modules = {
    shop: bool(errors, "modules.shop", mo.shop, true),
    slack: bool(errors, "modules.slack", mo.slack, true),
    airtable: bool(errors, "modules.airtable", mo.airtable, false),
  };

  const ship_fields = parseFields(errors, data.ship_fields ?? []);
  const payouts = section(errors, data, "payouts");
  const payout_blocks = parseBlocks(errors, payouts.blocks ?? [...DEFAULT_BLOCKS]);

  const env = section(errors, data, "env");
  const cleanEnv: Record<string, string> = {};
  for (const [key, value] of Object.entries(env)) {
    if (!/^[A-Z0-9_]+$/.test(key) || !/[A-Z]/.test(key)) {
      errors.push(`env: '${key}' isn't an environment variable name`);
      continue;
    }
    if (Array.isArray(value)) cleanEnv[key] = value.map(String).join(",");
    else if (typeof value === "boolean") cleanEnv[key] = value ? "true" : "false";
    else cleanEnv[key] = value === null || value === undefined ? "" : String(value);
  }

  if (errors.length) throw new SpecError(errors);
  return { reviews, reviewer_pay, multipliers, events, fraud, modules, ship_fields, payout_blocks, env: cleanEnv };
}

export const defaultSpec = (): Spec => parseSpec({});

/** Env defaults the spec implies on top of its own `env` block. */
export function specEnvDefaults(spec: Spec): Record<string, string> {
  const implied: Record<string, string> = {
    REVIEW_BACKEND: spec.reviews.mode === "own" ? "local" : "external",
    ENABLE_SHOP: spec.modules.shop ? "true" : "false",
  };
  if (!spec.modules.airtable) implied.AIRTABLE_SYNC_ENABLED = "false";
  return { ...implied, ...spec.env };
}

/** Read `ysws.json` (or `YSWS_SPEC`); a missing file means the defaults. */
export function loadSpec(env: NodeJS.ProcessEnv = process.env, baseDir = process.cwd()): Spec {
  const file = env.YSWS_SPEC || path.join(baseDir, "ysws.json");
  if (!existsSync(file)) return defaultSpec();
  let data: unknown;
  try {
    data = JSON.parse(readFileSync(file, "utf8"));
  } catch (exc) {
    throw new SpecError([`isn't valid JSON (${(exc as Error).message})`]);
  }
  return parseSpec(data);
}
