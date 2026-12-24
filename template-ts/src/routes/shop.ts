/** Shop: the public catalogue, a buyer's own orders, and admin order handling. */
import { and, asc, desc, eq, lt, type SQL } from "drizzle-orm";
import { Hono } from "hono";
import type { AppEnv } from "../context.js";
import { orders, type ShopItem, shopItems } from "../db/schema.js";
import { AUDIT, recordAudit } from "../lib/audit.js";
import { idParam, parseBody } from "../lib/body.js";
import { notFound } from "../lib/errors.js";
import { isAdmin, requireAdmin, requireUser } from "../lib/guards.js";
import { pageBody, readPage } from "../lib/pagination.js";
import { rateLimit } from "../lib/ratelimit.js";
import { closeOrder, createOrder, fulfillInput, fulfillmentMethod, fulfillOrder, itemInput, orderInput, serializeItem, serializeOrder } from "../services/shop.js";

export const shopRoutes = new Hono<AppEnv>();

/** Active items, cheapest first. Public, like the Django /shop page. */
shopRoutes.get("/shop/items", async (c) => {
  const rows = await c.get("deps").db.select().from(shopItems).where(eq(shopItems.isActive, true)).orderBy(asc(shopItems.price), asc(shopItems.id)).limit(500);
  return c.json({ next: null, previous: null, results: rows.map(serializeItem) });
});

shopRoutes.get("/shop/items/:id", async (c) => {
  const [item] = await c.get("deps").db.select().from(shopItems).where(and(eq(shopItems.id, idParam(c)), eq(shopItems.isActive, true)));
  if (!item) throw notFound();
  return c.json(serializeItem(item));
});

// Admin catalogue writes. The Django backend does this in its admin panel;
// this backend has no panel, so it's an API (audited).
const hours = (price: number, perHour: number) => (price / perHour).toFixed(2);

shopRoutes.post("/shop/items", async (c) => {
  const admin = requireAdmin(c);
  const { db, config } = c.get("deps");
  const data = await parseBody(c, itemInput);
  const item = await db.transaction(async (tx) => {
    const [row] = await tx
      .insert(shopItems)
      .values({ name: data.name, description: data.description, price: data.price, stock: data.stock, image: data.image, isActive: data.is_active, hoursEquivalent: hours(data.price, config.rules.currencyPerHour) })
      .returning();
    await recordAudit(tx, AUDIT.SHOP_ITEM_SAVED, { actor: admin, req: c.get("req"), target: { type: "shop.shopitem", id: row!.id }, metadata: { price: data.price, stock: data.stock, created: true } });
    return row!;
  });
  return c.json(serializeItem(item), 201);
});

shopRoutes.patch("/shop/items/:id", async (c) => {
  const admin = requireAdmin(c);
  const { db, config } = c.get("deps");
  const id = idParam(c);
  const data = await parseBody(c, itemInput.partial());
  const item = await db.transaction(async (tx) => {
    const set: Partial<ShopItem> = { updatedAt: new Date() };
    if (data.name !== undefined) set.name = data.name;
    if (data.description !== undefined) set.description = data.description;
    if (data.price !== undefined) {
      set.price = data.price;
      set.hoursEquivalent = hours(data.price, config.rules.currencyPerHour);
    }
    if (data.stock !== undefined) set.stock = data.stock;
    if (data.image !== undefined) set.image = data.image;
    if (data.is_active !== undefined) set.isActive = data.is_active;
    const [row] = await tx.update(shopItems).set(set).where(eq(shopItems.id, id)).returning();
    if (!row) throw notFound();
    await recordAudit(tx, AUDIT.SHOP_ITEM_SAVED, { actor: admin, req: c.get("req"), target: { type: "shop.shopitem", id }, metadata: { fields: Object.keys(data).sort() } });
    return row;
  });
  return c.json(serializeItem(item));
});

/** A buyer's own orders; admins see every order. */
shopRoutes.get("/shop/orders", async (c) => {
  const user = requireUser(c);
  const page = readPage(c);
  const where: SQL[] = [];
  if (!isAdmin(user)) where.push(eq(orders.userId, user.id));
  if (page.cursor) where.push(lt(orders.id, page.cursor));
  const rows = await c.get("deps").db.select().from(orders).innerJoin(shopItems, eq(shopItems.id, orders.itemId)).where(and(...where)).orderBy(desc(orders.id)).limit(page.size + 1);
  return c.json(pageBody(c, rows.map((r) => ({ id: r.orders.id, ...r })), page, (r) => serializeOrder(r.orders, r.shop_items)));
});

shopRoutes.get("/shop/orders/:id", async (c) => {
  const user = requireUser(c);
  const where = [eq(orders.id, idParam(c))];
  if (!isAdmin(user)) where.push(eq(orders.userId, user.id));
  const [row] = await c.get("deps").db.select().from(orders).innerJoin(shopItems, eq(shopItems.id, orders.itemId)).where(and(...where));
  if (!row) throw notFound();
  return c.json(serializeOrder(row.orders, row.shop_items));
});

shopRoutes.post("/shop/orders", rateLimit("shop_order"), async (c) => {
  const user = requireUser(c);
  const data = await parseBody(c, orderInput);
  const result = await createOrder(c.get("deps"), user, data.item_id, data.quantity, c.req.header("idempotency-key"), c.get("req"));
  return c.json(serializeOrder(result.order, result.item), result.created ? 201 : 200);
});

const withItem = async (c: Parameters<typeof requireUser>[0], orderId: number) => {
  const [row] = await c.get("deps").db.select().from(orders).innerJoin(shopItems, eq(shopItems.id, orders.itemId)).where(eq(orders.id, orderId));
  return c.json(serializeOrder(row!.orders, row!.shop_items));
};

shopRoutes.post("/shop/orders/:id/fulfill", async (c) => {
  const admin = requireAdmin(c);
  const id = idParam(c);
  const body = await parseBody(c, fulfillInput);
  await fulfillOrder(c.get("deps"), id, admin, fulfillmentMethod(body.method, body.physical_from), c.get("req"));
  return withItem(c, id);
});

for (const action of ["cancel", "refund"] as const) {
  shopRoutes.post(`/shop/orders/:id/${action}`, async (c) => {
    const admin = requireAdmin(c);
    const id = idParam(c);
    await closeOrder(c.get("deps"), id, admin, action, c.get("req"));
    return withItem(c, id);
  });
}
