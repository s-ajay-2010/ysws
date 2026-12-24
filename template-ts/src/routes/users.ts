/** The signed-in account, and admin-only account management (all audited). */
import { and, desc, eq, ilike, lt, or, type SQL } from "drizzle-orm";
import { Hono } from "hono";
import { z } from "zod";
import type { AppEnv } from "../context.js";
import { users } from "../db/schema.js";
import { AUDIT, recordAudit, userTarget } from "../lib/audit.js";
import { idParam, parseBody } from "../lib/body.js";
import { ApiError, notFound } from "../lib/errors.js";
import { isAdmin, requireAdmin, requireUser } from "../lib/guards.js";
import { pageBody, readPage } from "../lib/pagination.js";
import { rateLimit } from "../lib/ratelimit.js";
import { banUser, serializeUser, setReviewer, setRole, unbanUser } from "../services/accounts.js";
import { move } from "../services/ledger.js";

export const userRoutes = new Hono<AppEnv>();

// Everything but display_name is owned by Hack Club Auth, roles or the system.
const meInput = z.strictObject({ display_name: z.string().trim().min(1).max(150) });

userRoutes.get("/me", (c) => c.json(serializeUser(requireUser(c))));

const patchMe = async (c: Parameters<typeof requireUser>[0], id: number) => {
  const actor = requireUser(c);
  if (actor.id !== id && !isAdmin(actor)) throw new ApiError(403, "permission_denied", "You do not have permission to perform this action.");
  const data = await parseBody(c, meInput);
  const { db } = c.get("deps");
  const updated = await db.transaction(async (tx) => {
    const [row] = await tx.update(users).set({ displayName: data.display_name }).where(eq(users.id, id)).returning();
    if (!row) throw notFound();
    await recordAudit(tx, AUDIT.ACCOUNT_UPDATED, { actor, req: c.get("req"), target: userTarget(id), metadata: { fields: ["display_name"] } });
    return row;
  });
  return c.json(serializeUser(updated));
};
userRoutes.patch("/me", rateLimit("me_write"), (c) => patchMe(c, requireUser(c).id));

userRoutes.get("/users", rateLimit("user_list"), async (c) => {
  requireAdmin(c);
  const page = readPage(c);
  const where: SQL[] = [];
  const role = c.req.query("role");
  if (role === "user" || role === "admin") where.push(eq(users.role, role));
  const banned = c.req.query("banned");
  if (banned === "true" || banned === "false") where.push(eq(users.isBanned, banned === "true"));
  const q = (c.req.query("q") ?? "").trim().slice(0, 100);
  if (q) {
    const like = `%${q.replace(/[\\%_]/g, (m) => `\\${m}`)}%`;
    where.push(or(ilike(users.displayName, like), ilike(users.email, like))!);
  }
  if (page.cursor) where.push(lt(users.id, page.cursor));
  const rows = await c.get("deps").db.select().from(users).where(and(...where)).orderBy(desc(users.id)).limit(page.size + 1);
  return c.json(pageBody(c, rows, page, serializeUser));
});

/** Participants only ever resolve their own row; anyone else's id is a 404. */
userRoutes.get("/users/:id", async (c) => {
  const actor = requireUser(c);
  const id = idParam(c);
  if (id !== actor.id && !isAdmin(actor)) throw notFound();
  const [user] = await c.get("deps").db.select().from(users).where(eq(users.id, id));
  if (!user) throw notFound();
  return c.json(serializeUser(user));
});
userRoutes.patch("/users/:id", (c) => patchMe(c, idParam(c)));

userRoutes.post("/users/:id/role", async (c) => {
  const admin = requireAdmin(c);
  const data = await parseBody(c, z.object({ role: z.enum(["user", "admin"]), reason: z.string().max(300).default("") }));
  return c.json(serializeUser(await setRole(c.get("deps"), admin, idParam(c), data.role, data.reason, c.get("req"))));
});

userRoutes.post("/users/:id/reviewer", async (c) => {
  const admin = requireAdmin(c);
  const data = await parseBody(c, z.object({ is_reviewer: z.boolean(), reason: z.string().max(300).default("") }));
  return c.json(serializeUser(await setReviewer(c.get("deps"), admin, idParam(c), data.is_reviewer, data.reason, c.get("req"))));
});

userRoutes.post("/users/:id/ban", async (c) => {
  const admin = requireAdmin(c);
  const data = await parseBody(c, z.object({ reason: z.string().trim().min(1).max(300) }));
  return c.json(serializeUser(await banUser(c.get("deps"), admin, idParam(c), data.reason, c.get("req"))));
});

userRoutes.post("/users/:id/unban", async (c) => {
  const admin = requireAdmin(c);
  return c.json(serializeUser(await unbanUser(c.get("deps"), admin, idParam(c), c.get("req"))));
});

/** Admin balance correction: a new signed ledger row, never an edit; not on your own account. */
userRoutes.post("/users/:id/adjust", async (c) => {
  const admin = requireAdmin(c);
  const id = idParam(c);
  if (id === admin.id) throw new ApiError(403, "own_account", "You can't adjust your own balance; ask another admin.");
  const data = await parseBody(c, z.object({ amount: z.number().int().min(-10_000_000).max(10_000_000).refine((v) => v !== 0, "Must not be zero."), reason: z.string().trim().min(1).max(200) }));
  const key = (c.req.header("idempotency-key") ?? "").trim().slice(0, 40);
  const { db } = c.get("deps");
  const entry = await db.transaction(async (tx) => {
    const [target] = await tx.select({ id: users.id }).from(users).where(eq(users.id, id)).for("update");
    if (!target) throw notFound();
    const row = await move(tx, { userId: id, kind: "adjustment", amount: data.amount, reason: data.reason, idempotencyKey: `adjust:${admin.id}:${key || crypto.randomUUID()}` });
    await recordAudit(tx, AUDIT.LEDGER_ADJUSTED, { actor: admin, req: c.get("req"), target: userTarget(id), metadata: { amount: data.amount, reason: data.reason, ledger_entry: row.id } });
    return row;
  });
  return c.json({ id: entry.id, amount: entry.amount, reason: entry.reason }, 201);
});
