/**
 * Projects: validation, the program's ship questions, the project check and
 * Hackatime links. A project can change only while it can still be (re)shipped,
 * and never once it was paid.
 */
import { and, asc, eq, inArray, ne, notInArray } from "drizzle-orm";
import { z } from "zod";
import type { Deps } from "../context.js";
import type { Db } from "../db/index.js";
import { hackatimeAccounts, hackatimeLinks, ledgerEntries, type Project, projects } from "../db/schema.js";
import { ApiError, ValidationError } from "../lib/errors.js";
import type { ShipField } from "../spec.js";
import { evaluate, type CheckResult } from "./checks.js";
import { getLanguages, getTree, GitHubError, parseRepoUrl } from "./github.js";
import { fetchStats, HackatimeError } from "./hackatime.js";

export const EDITABLE_STATES = ["draft", "needs_checkpoint", "rejected"];

// -- input ---------------------------------------------------------------------
const repoUrl = z.string().max(500).transform((value, ctx) => {
  if (!value.trim()) return "";
  try {
    return `https://github.com/${parseRepoUrl(value).slug}`;
  } catch (err) {
    ctx.addIssue({ code: "custom", message: (err as Error).message });
    return z.NEVER;
  }
});
const demoUrl = z.string().max(500).transform((value, ctx) => {
  const v = value.trim();
  if (!v) return "";
  try {
    const u = new URL(v);
    if ((u.protocol === "http:" || u.protocol === "https:") && u.hostname) return v;
  } catch {
    /* fall through */
  }
  ctx.addIssue({ code: "custom", message: "Demo URL must be an http or https link." });
  return z.NEVER;
});

export const projectInput = z.strictObject({
  name: z.string().transform((v) => v.trim()).pipe(z.string().min(1, "Name is required.").max(120, "Ensure this field has no more than 120 characters.")),
  description: z.string().max(20_000).optional().default(""),
  repo_url: repoUrl.optional().default(""),
  demo_url: demoUrl.optional().default(""),
  extra: z.record(z.string(), z.unknown()).optional(),
});
// Read-only fields a client may echo back (the starter site doesn't) are refused loudly.
export const projectPatch = projectInput.partial();

const TEXT_LIMITS: Record<string, number> = { text: 200, long_text: 5000, url: 500 };

function cleanValue(field: ShipField, value: unknown): unknown {
  if (field.type === "checkbox") {
    if (typeof value !== "boolean") throw new Error("Must be true or false.");
    return value;
  }
  if (field.type === "number") {
    if (typeof value !== "number" || !Number.isFinite(value)) throw new Error("Must be a number.");
    if (Math.abs(value) > 1e9) throw new Error("Too large.");
    return value;
  }
  if (typeof value !== "string") throw new Error("Must be text.");
  const v = value.trim();
  if (field.type === "select") {
    if (!field.options.includes(v)) throw new Error("Pick one of the choices.");
    return v;
  }
  const limit = TEXT_LIMITS[field.type]!;
  if (v.length > limit) throw new Error(`At most ${limit} characters.`);
  if (field.type === "url") {
    try {
      const u = new URL(v);
      if (!(u.protocol === "https:" || u.protocol === "http:") || !u.hostname.includes(".")) throw new Error();
    } catch {
      throw new Error("Must be a link starting with https://.");
    }
  }
  return v;
}

/** Merge answers into `current`; `null` or "" clears one. Throws ValidationError. */
export function cleanExtra(fields: ShipField[], data: Record<string, unknown>, current: Record<string, unknown> = {}): Record<string, unknown> {
  const byKey = new Map(fields.map((f) => [f.key, f]));
  const out: Record<string, unknown> = Object.fromEntries(Object.entries(current).filter(([k]) => byKey.has(k)));
  const errors: Record<string, string> = {};
  for (const [key, value] of Object.entries(data)) {
    const field = byKey.get(key);
    if (!field) {
      errors[key] = "This program doesn't ask that.";
      continue;
    }
    if (value === null || value === "") {
      delete out[key];
      continue;
    }
    try {
      out[key] = cleanValue(field, value);
    } catch (err) {
      errors[key] = (err as Error).message;
    }
  }
  if (Object.keys(errors).length) throw new ValidationError({ extra: errors });
  return out;
}

export const missingFields = (fields: ShipField[], project: Project): string[] =>
  fields.filter((f) => f.required && [undefined, null, "", false].includes(project.extra?.[f.key] as never)).map((f) => f.key);

export const publicFields = (fields: ShipField[]) =>
  fields.map((f) => ({ key: f.key, label: f.label, type: f.type, required: f.required, help: f.help, options: [...f.options] }));

// -- reads -----------------------------------------------------------------------
export async function linkNames(db: Db, projectId: number): Promise<string[]> {
  const rows = await db.select({ name: hackatimeLinks.name }).from(hackatimeLinks).where(eq(hackatimeLinks.projectId, projectId)).orderBy(asc(hackatimeLinks.name));
  return rows.map((r) => r.name);
}

export async function serializeProject(db: Db, p: Project) {
  return {
    id: p.id,
    user: p.userId,
    name: p.name,
    description: p.description,
    repo_url: p.repoUrl,
    demo_url: p.demoUrl,
    extra: p.extra,
    hackatime_projects: await linkNames(db, p.id),
    cover_url: null,
    state: p.state,
    check_status: p.checkStatus,
    check_reasons: p.checkReasons,
    language_ratio: p.languageRatio,
    total_seconds: p.totalSeconds,
    source_files: p.sourceFiles,
    total_files: p.totalFiles,
    last_checked_at: p.lastCheckedAt?.toISOString() ?? null,
    reviewer_notes: p.reviewerNotes,
    created_at: p.createdAt.toISOString(),
    updated_at: p.updatedAt.toISOString(),
  };
}

/** Whether the owner may still change `project` or ship it again. */
export async function isEditable(db: Db, project: Project): Promise<boolean> {
  if (!EDITABLE_STATES.includes(project.state)) return false;
  const paid = await db.select({ id: ledgerEntries.id }).from(ledgerEntries).where(eq(ledgerEntries.projectId, project.id)).limit(1);
  return paid.length === 0;
}

export async function assertEditable(db: Db, project: Project): Promise<void> {
  if (!(await isEditable(db, project))) {
    throw new ApiError(409, "project_locked", "This project was shipped, so it can't be changed or deleted.");
  }
}

// -- the project check -------------------------------------------------------------
export interface CheckOutcome { result: CheckResult; source: "github" | "hackatime" | "none"; githubError: string | null }

export const outcomeBody = (o: CheckOutcome) => ({
  status: o.result.status,
  source: o.source,
  reasons: o.result.reasons,
  metrics: o.result.metrics,
  ...(o.githubError ? { github_error: o.githubError } : {}),
});

/** Check `project` against the program's rules and store the verdict. */
export async function runProjectCheck(deps: Deps, project: Project): Promise<CheckOutcome> {
  let githubLanguages: Record<string, number> = {};
  let paths: string[] = [];
  let githubError: string | null = null;
  if (project.repoUrl) {
    try {
      const ref = parseRepoUrl(project.repoUrl);
      githubLanguages = await getLanguages(deps.config, ref);
      paths = await getTree(deps.config, ref);
    } catch (err) {
      githubError = err instanceof GitHubError ? err.code : "unavailable";
      githubLanguages = {};
      paths = [];
    }
  }

  let hackatimeLanguages: Record<string, number> = {};
  let totalSeconds: number | null = null;
  const names = await linkNames(deps.db, project.id);
  if (names.length) {
    const [account] = await deps.db.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, project.userId));
    if (account?.accessToken && account.hackatimeUserId) {
      try {
        const stats = await fetchStats(deps, deps.enc.decrypt(account.accessToken), account.hackatimeUserId, names);
        hackatimeLanguages = stats.languages;
        totalSeconds = stats.totalSeconds;
      } catch (err) {
        if (!(err instanceof HackatimeError)) throw err;
      }
    }
  }

  const hasGithub = Object.keys(githubLanguages).length > 0;
  const source = hasGithub ? "github" : Object.keys(hackatimeLanguages).length ? "hackatime" : "none";
  const result = evaluate({ languages: hasGithub ? githubLanguages : hackatimeLanguages, filePaths: paths.length ? paths : null, totalSeconds }, deps.config.rules);

  await deps.db
    .update(projects)
    .set({
      checkStatus: result.status,
      checkReasons: result.reasons,
      languageRatio: result.metrics.language_ratio ?? null,
      sourceFiles: result.metrics.source_files ?? null,
      totalFiles: result.metrics.total_files ?? null,
      ...(totalSeconds !== null ? { totalSeconds } : {}),
      lastCheckedAt: new Date(),
      updatedAt: new Date(),
    })
    .where(eq(projects.id, project.id));
  return { result, source, githubError };
}

// -- Hackatime links -----------------------------------------------------------------
/** Link exactly `names`; none may already count towards another of the owner's projects. */
export async function setHackatimeProjects(deps: Deps, project: Project, names: string[]): Promise<void> {
  const wanted = [...new Set(names.map((n) => n.trim()).filter(Boolean))].sort();
  if (!wanted.length) throw new ApiError(400, "invalid", "Pick at least one Hackatime project.");
  const withComma = wanted.find((n) => n.includes(","));
  if (withComma) {
    throw new ApiError(400, "invalid", `"${withComma}" has a comma in its name, which Hackatime can't filter on. Rename the project in Hackatime, then pick it again.`);
  }
  const taken = await deps.db
    .select({ name: hackatimeLinks.name, other: projects.name })
    .from(hackatimeLinks)
    .innerJoin(projects, eq(projects.id, hackatimeLinks.projectId))
    .where(and(eq(hackatimeLinks.userId, project.userId), inArray(hackatimeLinks.name, wanted), ne(hackatimeLinks.projectId, project.id)))
    .orderBy(asc(hackatimeLinks.name));
  if (taken.length) throw new ApiError(400, "invalid", `"${taken[0]!.name}" is already linked to your project "${taken[0]!.other}".`);

  try {
    await deps.db.transaction(async (tx) => {
      // The same row lock submitProject holds: links can't change mid-ship.
      const [locked] = await tx.select().from(projects).where(eq(projects.id, project.id)).for("update");
      if (!locked || !(await isEditable(tx, locked))) throw new ApiError(400, "invalid", "Hackatime projects can't change once the project is shipped.");
      await tx.delete(hackatimeLinks).where(and(eq(hackatimeLinks.projectId, project.id), notInArray(hackatimeLinks.name, wanted)));
      await tx
        .insert(hackatimeLinks)
        .values(wanted.map((name) => ({ projectId: project.id, userId: project.userId, name })))
        .onConflictDoNothing({ target: [hackatimeLinks.userId, hackatimeLinks.name] });
      const mine = await linkNames(tx, project.id);
      if (mine.length !== wanted.length) throw new ApiError(400, "invalid", "One of those Hackatime projects was just linked elsewhere. Reload and try again.");
    });
  } catch (err) {
    if (err instanceof ApiError) throw err;
    throw new ApiError(400, "invalid", "One of those Hackatime projects was just linked elsewhere. Reload and try again.");
  }
}
