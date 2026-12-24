/**
 * Shop: place, fulfil, cancel and refund orders (port of
 * `apps/shop/services.py`). Every path is one transaction that locks what it
 * touches: the buyer first (so two orders can't spend one balance), then the
 * item (so stock can't be oversold). The ledger write is inside it, so a failed
 * order never leaves a charge behind.
 */
import { and, eq } from "drizzle-orm";
import { z } from "zod";
import { shopIsOpen } from "../config.js";
import type { Deps } from "../context.js";
import type { Db } from "../db/index.js";
import { type Order, orders, type ShopItem, shopItems, type User, users } from "../db/schema.js";
import { AUDIT, orderTarget, recordAudit } from "../lib/audit.js";
import { ApiError } from "../lib/errors.js";
import type { RequestInfo } from "../lib/request.js";
import { balanceFor } from "./accounts.js";
import { move } from "./ledger.js";

export const MAX_QUANTITY = 10;
const MAX_IDEMPOTENCY_KEY = 64;

export const orderInput = z.object({
  item_id: z.number().int().min(1),
  quantity: z.number().int().min(1).max(MAX_QUANTITY).default(1),
});

export const itemInput = z.strictObject({
  name: z.string().trim().min(1).max(120),
  description: z.string().max(5000).default(""),
  price: z.number().int().min(1).max(10_000_000),
  stock: z.number().int().min(0).max(1_000_000).default(0),
  image: z.union([z.literal(""), z.url({ protocol: /^https?$/ }).max(500)]).default(""),
  is_active: z.boolean().default(true),
});

export const fulfillInput = z.object({
  method: z.enum(["hcb", "physical"]),
  physical_from: z.enum(["hq", "local", ""]).default(""),
});

export function serializeItem(item: ShopItem) {
  return {
    id: item.id,
    name: item.name,
    description: item.description,
    price: item.price,
    hours_equivalent: item.hoursEquivalent,
    stock: item.stock,
    image: item.image || null,
    is_active: item.isActive,
    created_at: item.createdAt.toISOString(),
  };
}

export function serializeOrder(order: Order, item: ShopItem) {
  const iso = (d: Date | null) => d?.toISOString() ?? null;
  return {
    id: order.id,
    user: order.userId,
    item: serializeItem(item),
    quantity: order.quantity,
    unit_price: order.unitPrice,
    total_amount: order.totalAmount,
    state: order.state,
    refunded_amount: order.refundedAmount,
    placed_at: iso(order.placedAt),
    created_at: iso(order.createdAt),
    updated_at: iso(order.updatedAt),
    fulfilled_at: iso(order.fulfilledAt),
    fulfillment_method: order.fulfillmentMethod,
    fulfilled_by_name: order.fulfilledByName,
    cancelled_at: iso(order.cancelledAt),
    closed_at: iso(order.closedAt),
  };
}

/** Charge the buyer and reserve stock, once per idempotency key. */
export async function createOrder(
  deps: Deps,
  buyer: User,
  itemId: number,
  quantity: number,
  rawKey: string | undefined,
  req: RequestInfo | null,
): Promise<{ order: Order; item: ShopItem; created: boolean }> {
  if (!shopIsOpen(deps.config)) throw new ApiError(403, "shop_closed", "The shop is closed.");
  if (quantity < 1 || quantity > MAX_QUANTITY) {
    throw new ApiError(400, "invalid_quantity", `Quantity must be between 1 and ${MAX_QUANTITY}.`, { fields: ["quantity"] });
  }
  const key = (rawKey ?? "").trim();
  if (key.length > MAX_IDEMPOTENCY_KEY) {
    throw new ApiError(400, "invalid_idempotency_key", `Idempotency-Key must be at most ${MAX_IDEMPOTENCY_KEY} characters.`);
  }

  return deps.db.transaction(async (tx) => {
    // Every spend serialises on the buyer's row.
    await tx.select({ id: users.id }).from(users).where(eq(users.id, buyer.id)).for("update");
    if (key) {
      const [existing] = await tx.select().from(orders).where(and(eq(orders.userId, buyer.id), eq(orders.idempotencyKey, key)));
      if (existing) {
        const [item] = await tx.select().from(shopItems).where(eq(shopItems.id, existing.itemId));
        return { order: existing, item: item!, created: false };
      }
    }
    const [item] = await tx.select().from(shopItems).where(eq(shopItems.id, itemId)).for("update");
    if (!item) throw new ApiError(404, "not_found", "That item does not exist.");
    // A free item can't be charged for (the ledger refuses a zero movement).
    if (!item.isActive || item.price < 1) throw new ApiError(409, "item_unavailable", "That item is no longer available.");
    if (item.stock < quantity) throw new ApiError(409, "out_of_stock", "There is not enough stock for that quantity.");
    const total = item.price * quantity;
    if ((await balanceFor(tx, buyer.id)) < total) {
      throw new ApiError(409, "insufficient_balance", "You do not have enough currency for this order.", { fields: ["item_id", "quantity"] });
    }
    const [order] = await tx.insert(orders).values({ userId: buyer.id, itemId: item.id, quantity, unitPrice: item.price, totalAmount: total, idempotencyKey: key }).returning();
    const [updatedItem] = await tx.update(shopItems).set({ stock: item.stock - quantity, updatedAt: new Date() }).where(eq(shopItems.id, item.id)).returning();
    await move(tx, { userId: buyer.id, kind: "purchase", amount: -total, reason: `Order #${order!.id}: ${item.name}`, idempotencyKey: `order:${order!.id}:charge` });
    await recordAudit(tx, AUDIT.ORDER_PLACED, { actor: buyer, req, target: orderTarget(order!.id), metadata: { item: item.id, quantity, amount: total } });
    return { order: order!, item: updatedItem!, created: true };
  });
}

async function lockOrder(db: Db, id: number): Promise<Order> {
  const [order] = await db.select().from(orders).where(eq(orders.id, id)).for("update");
  if (!order) throw new ApiError(404, "not_found", "That order does not exist.");
  return order;
}

const refuseOwn = (order: Order, actor: User, verb: string) => {
  if (order.userId === actor.id) throw new ApiError(403, "own_order", `You can't ${verb} your own order; ask another admin.`);
};

/** Admin: mark a pending order as sent. The fulfiller is always the acting admin. */
export async function fulfillOrder(deps: Deps, orderId: number, actor: User, method: "hcb" | "physical_hq" | "physical_local", req: RequestInfo | null) {
  const name = (actor.displayName || actor.email || `user ${actor.id}`).slice(0, 150);
  return deps.db.transaction(async (tx) => {
    const order = await lockOrder(tx, orderId);
    refuseOwn(order, actor, "fulfil");
    if (order.state !== "pending") throw new ApiError(409, "invalid_state", "Only a pending order can be fulfilled.");
    const now = new Date();
    const [updated] = await tx
      .update(orders)
      .set({ state: "fulfilled", fulfilledAt: now, fulfillmentMethod: method, fulfilledById: actor.id, fulfilledByName: name, updatedAt: now })
      .where(eq(orders.id, orderId))
      .returning();
    await recordAudit(tx, AUDIT.ORDER_FULFILLED, { actor, req, target: orderTarget(orderId), metadata: { method, fulfilled_by_name: name } });
    return updated!;
  });
}

/** Admin: cancel (pending) or refund (pending or fulfilled); stock and currency go back, once. */
export async function closeOrder(deps: Deps, orderId: number, actor: User, action: "cancel" | "refund", req: RequestInfo | null) {
  return deps.db.transaction(async (tx) => {
    const order = await lockOrder(tx, orderId);
    refuseOwn(order, actor, action);
    const allowed = action === "cancel" ? ["pending"] : ["pending", "fulfilled"];
    if (!allowed.includes(order.state)) {
      throw new ApiError(409, "invalid_state", action === "cancel" ? "Only a pending order can be cancelled." : "This order cannot be refunded.");
    }
    const [item] = await tx.select().from(shopItems).where(eq(shopItems.id, order.itemId)).for("update");
    if (item) await tx.update(shopItems).set({ stock: item.stock + order.quantity, updatedAt: new Date() }).where(eq(shopItems.id, item.id));
    const verb = action === "cancel" ? "Cancelled" : "Refunded";
    await move(tx, { userId: order.userId, kind: "refund", amount: order.totalAmount, reason: `${verb} order #${order.id}: ${item?.name ?? ""}`, idempotencyKey: `order:${order.id}:refund` });
    const now = new Date();
    const [updated] = await tx
      .update(orders)
      .set({ state: action === "cancel" ? "cancelled" : "refunded", refundedAmount: order.totalAmount, closedAt: now, updatedAt: now, ...(action === "cancel" ? { cancelledAt: now } : {}) })
      .where(eq(orders.id, orderId))
      .returning();
    await recordAudit(tx, action === "cancel" ? AUDIT.ORDER_CANCELLED : AUDIT.ORDER_REFUNDED, {
      actor,
      req,
      target: orderTarget(orderId),
      metadata: { amount: order.totalAmount, quantity: order.quantity },
    });
    return updated!;
  });
}

export function fulfillmentMethod(method: string, physicalFrom: string): "hcb" | "physical_hq" | "physical_local" {
  if (method === "hcb") return "hcb";
  if (physicalFrom === "hq") return "physical_hq";
  if (physicalFrom === "local") return "physical_local";
  throw new ApiError(400, "invalid_fulfillment", "Say whether a physical order goes out from HQ or locally.", { fields: ["physical_from"] });
}
