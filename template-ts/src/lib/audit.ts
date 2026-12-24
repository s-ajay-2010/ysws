/**
 * Audit log writers. `recordAudit` raises if it cannot write (call it inside
 * the transaction of the action it records, so the action cannot happen
 * without its row); `tryRecordAudit` logs and carries on (failure paths).
 * Metadata that looks like a credential is refused.
 */
import { and, eq } from "drizzle-orm";
import type { Db } from "../db/index.js";
import { auditEvents, type User } from "../db/schema.js";
import type { RequestInfo } from "./request.js";

export const AUDIT = {
  AUTH_LOGIN_SUCCEEDED: "auth.login_succeeded",
  AUTH_LOGIN_FAILED: "auth.login_failed",
  AUTH_SIGNUP_BLOCKED: "auth.signup_blocked",
  AUTH_LOGOUT: "auth.logout",
  ACCOUNT_CREATED: "account.created",
  ACCOUNT_UPDATED: "account.updated",
  ACCOUNT_ROLE_CHANGED: "account.role_changed",
  ACCOUNT_REVIEWER_CHANGED: "account.reviewer_changed",
  ACCOUNT_BANNED: "account.banned",
  ACCOUNT_UNBANNED: "account.unbanned",
  HACKATIME_CONNECTED: "hackatime.connected",
  HACKATIME_DISCONNECTED: "hackatime.disconnected",
  HACKATIME_CONNECTION_FAILED: "hackatime.connection_failed",
  REVIEW_SUBMITTED: "review.submitted",
  REVIEW_DECIDED: "review.decided",
  ORDER_PLACED: "shop.order_placed",
  ORDER_FULFILLED: "shop.order_fulfilled",
  ORDER_CANCELLED: "shop.order_cancelled",
  ORDER_REFUNDED: "shop.order_refunded",
  SHOP_ITEM_SAVED: "shop.item_saved",
  LEDGER_ADJUSTED: "ledger.adjusted",
} as const;

const SECRET_MARKERS = ["token", "secret", "password", "authorization", "cookie", "code_verifier"];

export class UnsafeAuditMetadata extends Error {}

export interface AuditInput {
  actor?: Pick<User, "id" | "role"> | null;
  req?: RequestInfo | null;
  target?: { type: string; id: number | string } | null;
  metadata?: Record<string, unknown>;
  source?: "web" | "worker" | "admin" | "system";
}

export async function recordAudit(db: Db, action: string, input: AuditInput = {}): Promise<void> {
  const metadata = { ...(input.metadata ?? {}) };
  for (const key of Object.keys(metadata)) {
    if (SECRET_MARKERS.some((m) => key.toLowerCase().includes(m))) {
      throw new UnsafeAuditMetadata(`refusing to audit metadata key '${key}': it looks like a credential`);
    }
  }
  await db.insert(auditEvents).values({
    action,
    source: input.source ?? (input.req ? "web" : "system"),
    actorId: input.actor?.id ?? null,
    actorRole: input.actor?.role ?? "",
    targetType: input.target?.type ?? "",
    targetId: input.target ? String(input.target.id) : "",
    requestId: input.req?.requestId ?? "",
    ipAddress: input.req?.ip ?? null,
    userAgent: input.req?.userAgent ?? "",
    metadata,
  });
}

export async function tryRecordAudit(db: Db, action: string, input: AuditInput = {}): Promise<void> {
  try {
    await recordAudit(db, action, input);
  } catch (err) {
    console.warn(`audit write failed for ${action}: ${(err as Error).message}`);
  }
}

export async function hasAuditEvent(db: Db, action: string, target: { type: string; id: number | string }): Promise<boolean> {
  const rows = await db
    .select({ id: auditEvents.id })
    .from(auditEvents)
    .where(and(eq(auditEvents.action, action), eq(auditEvents.targetType, target.type), eq(auditEvents.targetId, String(target.id))))
    .limit(1);
  return rows.length > 0;
}

export const userTarget = (id: number) => ({ type: "accounts.user", id });
export const projectTarget = (id: number) => ({ type: "projects.project", id });
export const orderTarget = (id: number) => ({ type: "shop.order", id });
