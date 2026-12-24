import { eq } from "drizzle-orm";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { auditEvents, ledgerEntries, orders, shopItems, type User } from "../src/db/schema.js";
import { balanceFor } from "../src/services/accounts.js";
import { move } from "../src/services/ledger.js";
import { call, client, createTestEnv, makeUser, resetDb, type TestEnv } from "./helpers.js";

let env: TestEnv;
beforeAll(async () => {
  env = await createTestEnv();
});
afterAll(() => env.pg.close());
beforeEach(() => resetDb(env.db));

async function fund(user: User, amount: number) {
  await move(env.db, { userId: user.id, kind: "adjustment", amount, reason: "test", idempotencyKey: `fund:${user.id}:${amount}:${Math.random()}` });
}

async function item(attrs: Partial<typeof shopItems.$inferInsert> = {}) {
  const [row] = await env.db.insert(shopItems).values({ name: "Sticker", price: 30, stock: 5, ...attrs }).returning();
  return row!;
}

const order = (body: unknown, browser: Awaited<ReturnType<typeof client>>, key?: string) =>
  call(env, "POST", "/api/v1/shop/orders/", { client: browser, body, headers: key ? { "Idempotency-Key": key } : {} });

describe("shop", () => {
  it("lists active items publicly", async () => {
    await item();
    await item({ name: "Hidden", isActive: false });
    const body = await (await call(env, "GET", "/api/v1/shop/items/")).json();
    expect(body.results.map((i: { name: string }) => i.name)).toEqual(["Sticker"]);
  });

  it("charges the balance, takes stock and audits the order", async () => {
    const buyer = await makeUser(env.db);
    await fund(buyer, 100);
    const sticker = await item();
    const res = await order({ item_id: sticker.id, quantity: 2 }, await client(env.db, buyer));
    expect(res.status).toBe(201);
    expect(await res.json()).toMatchObject({ quantity: 2, unit_price: 30, total_amount: 60, state: "pending", item: { id: sticker.id, stock: 3 } });
    expect(await balanceFor(env.db, buyer.id)).toBe(40);
    const [stored] = await env.db.select().from(shopItems).where(eq(shopItems.id, sticker.id));
    expect(stored!.stock).toBe(3);
    const [audit] = await env.db.select().from(auditEvents).where(eq(auditEvents.action, "shop.order_placed"));
    expect(audit).toMatchObject({ actorId: buyer.id, metadata: { amount: 60, quantity: 2, item: sticker.id } });
  });

  it("refuses an order the balance can't cover, leaving no charge", async () => {
    const buyer = await makeUser(env.db);
    await fund(buyer, 29);
    const sticker = await item();
    const res = await order({ item_id: sticker.id }, await client(env.db, buyer));
    expect(res.status).toBe(409);
    expect((await res.json()).code).toBe("insufficient_balance");
    expect(await balanceFor(env.db, buyer.id)).toBe(29);
    expect(await env.db.select().from(orders)).toHaveLength(0);
  });

  it("can't be talked into spending one balance twice", async () => {
    const buyer = await makeUser(env.db);
    await fund(buyer, 50);
    const sticker = await item();
    const browser = await client(env.db, buyer);
    const results = await Promise.all([1, 2, 3].map(() => order({ item_id: sticker.id }, browser)));
    expect(results.map((r) => r.status).sort()).toEqual([201, 409, 409]);
    expect(await balanceFor(env.db, buyer.id)).toBe(20);
  });

  it("returns the first order for a replayed Idempotency-Key", async () => {
    const buyer = await makeUser(env.db);
    await fund(buyer, 100);
    const sticker = await item();
    const browser = await client(env.db, buyer);
    const first = await order({ item_id: sticker.id }, browser, "key-1");
    const again = await order({ item_id: sticker.id }, browser, "key-1");
    expect(first.status).toBe(201);
    expect(again.status).toBe(200);
    expect((await again.json()).id).toBe((await first.json()).id);
    expect(await balanceFor(env.db, buyer.id)).toBe(70);
  });

  it("refuses out-of-stock, inactive and oversized orders", async () => {
    const buyer = await makeUser(env.db);
    await fund(buyer, 10_000);
    const browser = await client(env.db, buyer);
    expect((await (await order({ item_id: (await item({ stock: 0 })).id }, browser)).json()).code).toBe("out_of_stock");
    expect((await (await order({ item_id: (await item({ isActive: false })).id }, browser)).json()).code).toBe("item_unavailable");
    expect((await order({ item_id: (await item()).id, quantity: 11 }, browser)).status).toBe(400);
  });

  it("is closed when the program has no shop", async () => {
    const closed = await createTestEnv({}, { modules: { shop: false } });
    const buyer = await makeUser(closed.db);
    const [row] = await closed.db.insert(shopItems).values({ name: "X", price: 1, stock: 1 }).returning();
    const res = await call(closed, "POST", "/api/v1/shop/orders/", { client: await client(closed.db, buyer), body: { item_id: row!.id } });
    expect(res.status).toBe(403);
    expect((await (await call(closed, "GET", "/api/v1/session")).json()).shop_open).toBe(false);
    await closed.pg.close();
  });

  it("lets only another admin refund, restoring balance and stock once", async () => {
    const buyer = await makeUser(env.db);
    const admin = await makeUser(env.db, { role: "admin" });
    await fund(buyer, 100);
    await fund(admin, 100);
    const sticker = await item();
    const placed = await (await order({ item_id: sticker.id }, await client(env.db, buyer))).json();
    const asBuyer = await client(env.db, buyer);
    const asAdmin = await client(env.db, admin);

    expect((await call(env, "POST", `/api/v1/shop/orders/${placed.id}/refund/`, { client: asBuyer })).status).toBe(403);
    const refunded = await call(env, "POST", `/api/v1/shop/orders/${placed.id}/refund/`, { client: asAdmin });
    expect(refunded.status).toBe(200);
    expect((await refunded.json()).state).toBe("refunded");
    expect(await balanceFor(env.db, buyer.id)).toBe(100);
    const [stock] = await env.db.select().from(shopItems).where(eq(shopItems.id, sticker.id));
    expect(stock!.stock).toBe(5);
    expect((await call(env, "POST", `/api/v1/shop/orders/${placed.id}/refund/`, { client: asAdmin })).status).toBe(409);
    expect(await env.db.select().from(ledgerEntries).where(eq(ledgerEntries.kind, "refund"))).toHaveLength(1);

    // An admin's own order needs another admin.
    const own = await (await order({ item_id: sticker.id }, asAdmin)).json();
    const self = await call(env, "POST", `/api/v1/shop/orders/${own.id}/cancel/`, { client: asAdmin });
    expect((await self.json()).code).toBe("own_order");
  });

  it("shows buyers only their own orders", async () => {
    const a = await makeUser(env.db);
    const b = await makeUser(env.db);
    await fund(a, 100);
    const sticker = await item();
    const placed = await (await order({ item_id: sticker.id }, await client(env.db, a))).json();
    const asB = await client(env.db, b);
    expect((await (await call(env, "GET", "/api/v1/shop/orders/", { client: asB })).json()).results).toHaveLength(0);
    expect((await call(env, "GET", `/api/v1/shop/orders/${placed.id}/`, { client: asB })).status).toBe(404);
    const wallet = await (await call(env, "GET", "/api/v1/ledger/", { client: await client(env.db, a) })).json();
    expect(wallet.results.map((r: { amount: number }) => r.amount)).toEqual([-30, 100]);
  });
});
