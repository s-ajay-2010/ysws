/**
 * Ship flow and Ari decisions (port of `apps/reviews/services.py`).
 *
 * `submitProject` runs the project check, hands a ready project to Ari and
 * records the submission; `applyAriEvent` turns a verified webhook into a state
 * change and, on approval, one currency credit.
 */
import { eq } from "drizzle-orm";
import type { Deps } from "../context.js";
import type { Db } from "../db/index.js";
import { ariDeliveries, hackatimeLinks, type Project, projects, type Review, reviews, type User, users } from "../db/schema.js";
import { AUDIT, projectTarget, recordAudit } from "../lib/audit.js";
import { ApiError } from "../lib/errors.js";
import type { RequestInfo } from "../lib/request.js";
import { submitShip } from "./ari.js";
import { creditShip } from "./ledger.js";
import { type CheckOutcome, isEditable, linkNames, missingFields, runProjectCheck } from "./projects.js";

const MAX_APPROVED_MINUTES = 60_000;
const DECISION_EVENTS: Record<string, "approved" | "changes" | "rejected"> = {
  "review.approved": "approved",
  "review.changes": "changes",
  "review.rejected": "rejected",
};

// The project state machine: (transition) -> allowed sources and the target.
const TRANSITIONS = {
  mark_submitted: { from: ["draft", "needs_checkpoint", "rejected"], to: "in_review" },
  request_changes: { from: ["draft", "in_review", "rejected"], to: "needs_checkpoint" },
  approve: { from: ["in_review"], to: "approved" },
  reject: { from: ["in_review"], to: "rejected" },
} as const;

/** The target state, or null when the current state forbids the transition. */
export function transition(state: string, name: keyof typeof TRANSITIONS): string | null {
  const t = TRANSITIONS[name];
  return (t.from as readonly string[]).includes(state) ? t.to : null;
}

async function lockProject(db: Db, id: number): Promise<Project | undefined> {
  const [row] = await db.select().from(projects).where(eq(projects.id, id)).for("update");
  return row;
}

export function serializeReview(r: Review) {
  return {
    id: r.id,
    ari_id: r.ariId,
    status: r.status,
    version: r.version,
    approved_seconds: r.approvedSeconds,
    last_event: r.lastEvent,
    submitted_at: r.submittedAt.toISOString(),
    decided_at: r.decidedAt?.toISOString() ?? null,
  };
}

/** What the project is still missing before Ari can review it. */
export async function submissionProblems(deps: Deps, project: Project, owner: User): Promise<string[]> {
  const problems: string[] = [];
  if (!project.repoUrl) problems.push("repo_url");
  if (!project.demoUrl) problems.push("demo_url");
  if (!owner.email) problems.push("email");
  if (!owner.slackId) problems.push("slack_id");
  const links = await deps.db.select({ id: hackatimeLinks.id }).from(hackatimeLinks).where(eq(hackatimeLinks.projectId, project.id)).limit(1);
  if (!links.length) problems.push("hackatime");
  else if (!project.totalSeconds) problems.push("hackatime_time");
  return problems.concat(missingFields(deps.config.spec.ship_fields, project).map((k) => `extra.${k}`));
}

/** The body Ari's ingest API expects for one project. */
export async function buildPayload(deps: Deps, db: Db, project: Project, owner: User): Promise<Record<string, unknown>> {
  const maker: Record<string, unknown> = {
    email: owner.email ?? "",
    name: owner.displayName || owner.email || `user ${owner.id}`,
    slack_id: owner.slackId ?? "",
  };
  if (project.totalSeconds) maker.program_minutes = Math.floor(project.totalSeconds / 60);
  const program = deps.config.program;
  const meta: Record<string, unknown> = { program: program.name, program_slug: program.slug };
  const fields = deps.config.spec.ship_fields;
  if (fields.length) meta.fields = fields.map((f) => ({ key: f.key, label: f.label, type: f.type, value: project.extra?.[f.key] ?? null }));
  const payload: Record<string, unknown> = {
    external_id: String(project.id),
    title: project.name,
    description: project.description || project.name,
    maker,
    repo_url: project.repoUrl,
    demo_url: project.demoUrl,
    track: program.track,
    meta,
  };
  const names = await linkNames(db, project.id);
  if (names.length) payload.hackatime_projects = names;
  return payload;
}

export interface ShipResult { state: string; review: Review | null; check: CheckOutcome }

/**
 * Check, then send `project` to Ari. A failed check holds the project at
 * needs_checkpoint instead of submitting it; a pass or an inconclusive check
 * goes to Ari, where a reviewer decides.
 */
export async function submitProject(deps: Deps, project: Project, actor: User, req: RequestInfo | null): Promise<ShipResult> {
  // Before the check: its failure path moves the project to needs_checkpoint,
  // which must never pull a project out of review.
  if (project.state === "in_review") throw new ApiError(409, "already_in_review", "This project is already with the reviewers.");
  if (!(await isEditable(deps.db, project))) throw new ApiError(409, "invalid_state", "This project cannot be shipped right now.");
  const [owner] = await deps.db.select().from(users).where(eq(users.id, project.userId));
  if (deps.config.requireVerification && !owner!.isEligible) {
    throw new ApiError(
      403,
      "not_verified",
      "Verify your Hack Club account before shipping: finish verification at auth.hackclub.com, then sign out and in again.",
    );
  }
  const outcome = await runProjectCheck(deps, project);

  if (outcome.result.status === "fail") {
    const state = await deps.db.transaction(async (tx) => {
      const locked = await lockProject(tx, project.id);
      if (!locked) return project.state;
      const next = transition(locked.state, "request_changes");
      if (!next) return locked.state;
      await tx.update(projects).set({ state: next, updatedAt: new Date() }).where(eq(projects.id, locked.id));
      return next;
    });
    return { state, review: null, check: outcome };
  }

  const [fresh] = await deps.db.select().from(projects).where(eq(projects.id, project.id));
  if (!fresh) throw new ApiError(404, "not_found", "This project no longer exists.");
  const problems = await submissionProblems(deps, fresh, owner!);
  if (problems.length) {
    throw new ApiError(409, "incomplete_submission", "This project is missing something the reviewers need.", { fields: problems });
  }

  return deps.db.transaction(async (tx) => {
    const locked = await lockProject(tx, project.id);
    if (!locked) throw new ApiError(404, "not_found", "This project no longer exists.");
    // Built under the row lock, so what Ari reviews matches what is stored.
    const payload = await buildPayload(deps, tx, locked, owner!);
    const [existing] = await tx.select().from(reviews).where(eq(reviews.projectId, locked.id)).for("update");
    if (existing?.status === "pending") throw new ApiError(409, "already_in_review", "This project is already with the reviewers.");
    const next = transition(locked.state, "mark_submitted");
    if (!next) throw new ApiError(409, "invalid_state", "This project cannot be shipped right now.");

    // The lock is held across the Ari call on purpose: a project has one live
    // submission, and Ari dedupes on external_id, so a reply lost after Ari
    // accepted it is recovered by shipping again.
    const ariId = await submitShip(deps.config, payload);
    await tx.update(projects).set({ state: next, updatedAt: new Date() }).where(eq(projects.id, locked.id));
    const values = { ariId, status: "pending", lastEvent: "", approvedSeconds: null, decidedAt: null, submittedAt: new Date(), updatedAt: new Date() };
    const [review] = existing
      ? await tx.update(reviews).set({ ...values, version: existing.version + 1 }).where(eq(reviews.id, existing.id)).returning()
      : await tx.insert(reviews).values({ ...values, projectId: locked.id }).returning();
    await recordAudit(tx, AUDIT.REVIEW_SUBMITTED, {
      actor,
      req,
      target: projectTarget(locked.id),
      metadata: { ari_id: ariId, pipeline: "ari", version: review!.version, check: outcome.result.status },
    });
    return { state: next, review: review!, check: outcome };
  });
}

function approvedMinutes(payload: Record<string, unknown>): number {
  const review = payload.review;
  const value = review && typeof review === "object" ? (review as Record<string, unknown>).approved_minutes : undefined;
  if (typeof value !== "number" || !Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(Math.trunc(value), MAX_APPROVED_MINUTES));
}

export interface ApplyResult { handled: boolean; duplicate?: boolean; reason?: string; projectId?: number }

/** Apply one verified webhook, exactly once per delivery id. */
export async function applyAriEvent(deps: Deps, payload: Record<string, unknown>, deliveryId: string): Promise<ApplyResult> {
  const event = String(payload.event ?? "");
  const externalId = String(payload.external_id ?? "");

  return deps.db.transaction(async (tx) => {
    const created = await tx
      .insert(ariDeliveries)
      .values({ deliveryId: deliveryId.slice(0, 128), event: event.slice(0, 64), externalId: externalId.slice(0, 64) })
      .onConflictDoNothing({ target: ariDeliveries.deliveryId })
      .returning({ id: ariDeliveries.id });
    if (!created.length) return { handled: true, duplicate: true };

    const project = /^\d{1,9}$/.test(externalId) ? await lockProject(tx, Number(externalId)) : undefined;
    if (!project) return { handled: false, reason: "unknown_project" };
    const [review] = await tx.select().from(reviews).where(eq(reviews.projectId, project.id)).for("update");
    if (!review) return { handled: false, reason: "unknown_review", projectId: project.id };
    const status = DECISION_EVENTS[event];
    if (!status) return { handled: false, reason: "ignored_event", projectId: project.id };
    if (!review.ariId) return { handled: false, reason: "not_an_ari_review", projectId: project.id };
    // The decision must name the live submission: one for an older submission
    // arriving after a resubmission (or naming none) is ignored.
    if (String(payload.id ?? "") !== review.ariId) return { handled: false, reason: "stale_submission", projectId: project.id };
    // Only a project waiting on the reviewers can be decided: a late decision
    // must not pay a project that was sent back, or rewrite a decided one.
    if (project.state !== "in_review") return { handled: false, reason: "invalid_state", projectId: project.id };

    let approvedSeconds: number | null = null;
    let next: string | null;
    if (status === "approved") {
      approvedSeconds = approvedMinutes(payload) * 60;
      // Never pay for more time than the project logged.
      if (project.totalSeconds !== null) approvedSeconds = Math.min(approvedSeconds, Math.max(0, project.totalSeconds));
      next = transition(project.state, "approve");
    } else next = transition(project.state, status === "changes" ? "request_changes" : "reject");

    await tx.update(projects).set({ state: next!, updatedAt: new Date() }).where(eq(projects.id, project.id));
    await tx
      .update(reviews)
      .set({ status, lastEvent: event.slice(0, 64), decidedAt: new Date(), approvedSeconds, updatedAt: new Date() })
      .where(eq(reviews.id, review.id));
    let credit = null;
    if (status === "approved") credit = await creditShip(tx, deps.config, project, approvedSeconds!);
    await recordAudit(tx, AUDIT.REVIEW_DECIDED, {
      target: projectTarget(project.id),
      metadata: { event, ari_id: review.ariId, ...(credit ? { amount: credit.amount, ledger_entry: credit.id } : {}) },
      source: "system",
    });
    return { handled: true, projectId: project.id };
  });
}
