import { and, desc, eq, lt, type SQL } from "drizzle-orm";
import { Hono } from "hono";
import type { AppEnv } from "../context.js";
import { ledgerEntries } from "../db/schema.js";
import { isAdmin, requireUser } from "../lib/guards.js";
import { pageBody, readPage } from "../lib/pagination.js";
import { balanceFor } from "../services/accounts.js";
import { serializeEntry } from "../services/ledger.js";

export const ledgerRoutes = new Hono<AppEnv>();

/** Your own rows, or anyone's for an admin (`?mine=1` reads an admin's own wallet). */
ledgerRoutes.get("/ledger", async (c) => {
  const user = requireUser(c);
  const page = readPage(c);
  const where: SQL[] = [];
  if (!isAdmin(user) || c.req.query("mine") === "1") where.push(eq(ledgerEntries.userId, user.id));
  if (page.cursor) where.push(lt(ledgerEntries.id, page.cursor));
  const rows = await c.get("deps").db.select().from(ledgerEntries).where(and(...where)).orderBy(desc(ledgerEntries.id)).limit(page.size + 1);
  return c.json(pageBody(c, rows, page, serializeEntry));
});

ledgerRoutes.get("/ledger/balance", async (c) => {
  const user = requireUser(c);
  return c.json({ balance: await balanceFor(c.get("deps").db, user.id) });
});
