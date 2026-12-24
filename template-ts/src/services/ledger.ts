/**
 * Ledger writers and payouts (ports of `apps/ledger/services.py` and
 * `payouts.py`). Every write names its idempotency key, so a replay is a no-op.
 * A ship credit is unique per project, however many approvals arrive.
 */
import { and, desc, eq, isNotNull, ne } from "drizzle-orm";
import type { Config } from "../config.js";
import type { Db } from "../db/index.js";
import { type LedgerEntry, ledgerEntries, type Project, projects, reviews } from "../db/schema.js";

export interface Payout { amount: number; seconds: number; base: number; multiplier: number; parts: Record<string, unknown>[] }

const round = (value: number) => Math.round(value + Number.EPSILON); // half up for positive amounts

export function activeEvents(config: Config, at: Date) {
  if (!config.spec.multipliers.events) return [];
  return config.spec.events.filter((e) => e.starts_at <= at && e.ends_at > at);
}

/** Approved ships in a row before this one; a rejection ends the run. */
export async function approvedStreak(db: Db, userId: number, excludeProjectId: number): Promise<number> {
  const rows = await db
    .select({ status: reviews.status })
    .from(reviews)
    .innerJoin(projects, eq(projects.id, reviews.projectId))
    .where(and(eq(projects.userId, userId), isNotNull(reviews.decidedAt), ne(reviews.projectId, excludeProjectId)))
    .orderBy(desc(reviews.decidedAt));
  let streak = 0;
  for (const { status } of rows) {
    if (status === "approved") streak += 1;
    else if (status === "rejected") break;
  }
  return streak;
}

/** Run the program's payout blocks (`payouts.blocks`) in order. */
export async function shipPayout(db: Db, config: Config, userId: number, project: Project, seconds: number, at = new Date(), quality: number | null = null): Promise<Payout> {
  const cap = config.rules.maxHoursPerProject;
  const approved = cap ? Math.min(seconds, cap * 3600) : seconds;
  const base = (approved / 3600) * config.rules.currencyPerHour;
  const m = config.spec.multipliers;
  const firstShip = (await db.select({ id: ledgerEntries.id }).from(ledgerEntries).where(and(eq(ledgerEntries.userId, userId), eq(ledgerEntries.kind, "ship"))).limit(1)).length === 0;
  let amount = base;
  let multiplier = 1;
  const parts: Record<string, unknown>[] = [];
  const scale = (name: string, factor: number) => {
    amount *= factor;
    multiplier *= factor;
    parts.push({ name, multiplier: factor });
  };
  for (const block of config.spec.payout_blocks) {
    if (block.type === "quality" && m.quality.enabled) {
      scale("Quality score", Math.min(Math.max(quality ?? m.quality.default, m.quality.min), m.quality.max));
    } else if (block.type === "first_ship" && m.first_ship.enabled && firstShip) {
      scale("First ship", m.first_ship.multiplier);
    } else if (block.type === "streak" && m.streak.enabled) {
      const streak = await approvedStreak(db, userId, project.id);
      if (streak) scale(`Streak of ${streak}`, Math.round(Math.min(1 + m.streak.step * streak, m.streak.max) * 1e4) / 1e4);
    } else if (block.type === "events") {
      for (const event of activeEvents(config, at)) if (event.ship_multiplier !== 1) scale(event.name, event.ship_multiplier);
    } else if (block.type === "bonus" && (block.when === "always" || firstShip)) {
      amount += block.amount;
      parts.push({ name: block.label, add: block.amount });
    } else if (block.type === "cap" && amount > block.max) {
      amount = block.max;
      parts.push({ name: block.label, cap: block.max });
    }
  }
  return { amount: round(amount), seconds: approved, base: round(base), multiplier: Math.round(multiplier * 1e4) / 1e4, parts };
}

/**
 * Credit a project's approved time, once. A second approval of the same
 * project returns the existing row (the (project, kind) constraint backs it).
 */
export async function creditShip(db: Db, config: Config, project: Project, seconds: number): Promise<LedgerEntry | null> {
  if (seconds <= 0) return null;
  const existing = await db.select().from(ledgerEntries).where(and(eq(ledgerEntries.projectId, project.id), eq(ledgerEntries.kind, "ship"))).limit(1);
  if (existing[0]) return existing[0];
  const payout = await shipPayout(db, config, project.userId, project, seconds);
  if (payout.amount <= 0) return null;
  const inserted = await db
    .insert(ledgerEntries)
    .values({
      userId: project.userId,
      projectId: project.id,
      kind: "ship",
      seconds: payout.seconds,
      amount: payout.amount,
      multiplier: payout.multiplier.toFixed(4),
      details: { base: payout.base, parts: payout.parts },
      reason: `Approved ship: ${project.name}`.slice(0, 200),
      idempotencyKey: `ship:${project.id}`,
    })
    .onConflictDoNothing()
    .returning();
  if (inserted[0]) return inserted[0];
  const [row] = await db.select().from(ledgerEntries).where(and(eq(ledgerEntries.projectId, project.id), eq(ledgerEntries.kind, "ship")));
  return row ?? null;
}

/** A signed movement with its own idempotency key (purchases, refunds, adjustments). */
export async function move(db: Db, entry: { userId: number; kind: "purchase" | "refund" | "adjustment"; amount: number; reason: string; idempotencyKey: string }): Promise<LedgerEntry> {
  if (entry.amount === 0) throw new Error("a ledger movement must be non-zero");
  const inserted = await db
    .insert(ledgerEntries)
    .values({ ...entry, reason: entry.reason.slice(0, 200) })
    .onConflictDoNothing({ target: ledgerEntries.idempotencyKey })
    .returning();
  if (inserted[0]) return inserted[0];
  const [row] = await db.select().from(ledgerEntries).where(eq(ledgerEntries.idempotencyKey, entry.idempotencyKey));
  return row!;
}

export function serializeEntry(e: LedgerEntry) {
  return {
    id: e.id,
    kind: e.kind,
    amount: e.amount,
    seconds: e.seconds,
    multiplier: e.multiplier,
    details: e.details,
    reason: e.reason,
    project: e.projectId,
    created_at: e.createdAt.toISOString(),
  };
}
