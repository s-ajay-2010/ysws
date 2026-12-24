/** Projects: CRUD, Hackatime links, the project check and shipping. */
import { and, desc, eq, lt, type SQL } from "drizzle-orm";
import { Hono } from "hono";
import { z } from "zod";
import type { AppEnv } from "../context.js";
import { type Project, projects, type User } from "../db/schema.js";
import { idParam, parseBody } from "../lib/body.js";
import { ApiError, forbidden, notFound } from "../lib/errors.js";
import { canReview, isAdmin, requireUser } from "../lib/guards.js";
import { pageBody, readPage } from "../lib/pagination.js";
import { rateLimit } from "../lib/ratelimit.js";
import { AriError } from "../services/ari.js";
import { HackatimeError, listProjects, NotLinked } from "../services/hackatime.js";
import { assertEditable, cleanExtra, outcomeBody, projectInput, projectPatch, runProjectCheck, serializeProject, setHackatimeProjects } from "../services/projects.js";
import { serializeReview, submitProject } from "../services/reviews.js";

export const projectRoutes = new Hono<AppEnv>();

/**
 * Admins see every project. Reviewers do too, unless the program requires a
 * signed NDA (that check lives in the Django backend only, so here only admins).
 */
function seesAll(c: { get: (k: "deps") => { config: { spec: { reviews: { require_nda: boolean } } } } }, user: User): boolean {
  if (isAdmin(user)) return true;
  return canReview(user) && !c.get("deps").config.spec.reviews.require_nda;
}

async function load(c: Parameters<typeof requireUser>[0], mode: "read" | "owner"): Promise<{ user: User; project: Project }> {
  const user = requireUser(c);
  const [project] = await c.get("deps").db.select().from(projects).where(eq(projects.id, idParam(c)));
  // Reads hide other people's projects as 404; owner-only writes answer 403.
  if (!project) throw notFound();
  if (project.userId === user.id) return { user, project };
  if (mode === "owner") throw forbidden();
  if (!seesAll(c, user)) throw notFound();
  return { user, project };
}

projectRoutes.get("/projects", async (c) => {
  const user = requireUser(c);
  const page = readPage(c);
  const where: SQL[] = [];
  if (!seesAll(c, user)) where.push(eq(projects.userId, user.id));
  if (page.cursor) where.push(lt(projects.id, page.cursor));
  const db = c.get("deps").db;
  const rows = await db.select().from(projects).where(and(...where)).orderBy(desc(projects.id)).limit(page.size + 1);
  const body = pageBody(c, rows, page, (p) => p);
  return c.json({ ...body, results: await Promise.all(body.results.map((p) => serializeProject(db, p))) });
});

projectRoutes.post("/projects", async (c) => {
  const user = requireUser(c);
  const { db, config } = c.get("deps");
  const data = await parseBody(c, projectInput);
  const extra = data.extra ? cleanExtra(config.spec.ship_fields, data.extra) : {};
  const [project] = await db
    .insert(projects)
    .values({ userId: user.id, name: data.name, description: data.description, repoUrl: data.repo_url, demoUrl: data.demo_url, extra })
    .returning();
  return c.json(await serializeProject(db, project!), 201);
});

projectRoutes.get("/projects/:id", async (c) => {
  const { project } = await load(c, "read");
  return c.json(await serializeProject(c.get("deps").db, project));
});

const update = async (c: Parameters<typeof requireUser>[0], partial: boolean) => {
  const { project } = await load(c, "owner");
  const { db, config } = c.get("deps");
  await assertEditable(db, project);
  const data = await parseBody(c, partial ? projectPatch : projectInput);
  const set: Partial<Project> = { updatedAt: new Date() };
  if (data.name !== undefined) set.name = data.name;
  if (data.description !== undefined) set.description = data.description;
  if (data.repo_url !== undefined) set.repoUrl = data.repo_url;
  if (data.demo_url !== undefined) set.demoUrl = data.demo_url;
  if (data.extra !== undefined) set.extra = cleanExtra(config.spec.ship_fields, data.extra, project.extra);
  const [saved] = await db.update(projects).set(set).where(eq(projects.id, project.id)).returning();
  return c.json(await serializeProject(db, saved!));
};
projectRoutes.patch("/projects/:id", (c) => update(c, true));
projectRoutes.put("/projects/:id", (c) => update(c, false));

projectRoutes.delete("/projects/:id", async (c) => {
  const { project } = await load(c, "owner");
  const db = c.get("deps").db;
  await assertEditable(db, project);
  await db.delete(projects).where(eq(projects.id, project.id));
  return c.body(null, 204);
});

projectRoutes.put("/projects/:id/hackatime", async (c) => {
  const { user, project } = await load(c, "owner");
  const deps = c.get("deps");
  await assertEditable(deps.db, project);
  const parsed = z.object({ names: z.array(z.string().max(200)).max(50) }).safeParse(await c.req.json().catch(() => null));
  if (!parsed.success) throw new ApiError(400, "invalid", "Send names as a list of strings.");
  let available: Set<string>;
  try {
    available = new Set((await listProjects(deps, user.id)).map((p) => p.name));
  } catch (err) {
    if (err instanceof NotLinked) throw new ApiError(409, "hackatime_not_linked", "Connect Hackatime first.");
    if (err instanceof HackatimeError) throw new ApiError(503, "hackatime_unavailable", "Hackatime isn't answering right now.");
    throw err;
  }
  const unknown = [...new Set(parsed.data.names.map((n) => n.trim()))].filter((n) => n && !available.has(n)).sort();
  if (unknown.length) throw new ApiError(400, "invalid", `"${unknown[0]}" is not one of your Hackatime projects.`);
  await setHackatimeProjects(deps, project, parsed.data.names);
  const [fresh] = await deps.db.select().from(projects).where(eq(projects.id, project.id));
  return c.json(await serializeProject(deps.db, fresh!));
});

projectRoutes.post("/projects/:id/check", rateLimit("project_check"), async (c) => {
  // Not once shipped: the stored verdict is what the reviewers saw.
  const { project } = await load(c, "owner");
  const deps = c.get("deps");
  await assertEditable(deps.db, project);
  return c.json(outcomeBody(await runProjectCheck(deps, project)));
});

projectRoutes.post("/projects/:id/ship", rateLimit("project_ship"), async (c) => {
  const { user, project } = await load(c, "owner");
  let result;
  try {
    result = await submitProject(c.get("deps"), project, user, c.get("req"));
  } catch (err) {
    if (!(err instanceof AriError)) throw err;
    console.warn(`ari submission failed: ${err.code}`);
    const status = err.status && err.status >= 400 && err.status < 600 ? err.status : 502;
    return c.json({ detail: err.message, code: "review_unavailable" }, status as 502);
  }
  return c.json({ state: result.state, check: outcomeBody(result.check), ...(result.review ? { review: serializeReview(result.review) } : {}) });
});
