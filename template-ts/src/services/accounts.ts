/**
 * Accounts: turning verified OIDC claims into a user, and the audited role and
 * account-state changes. Every change locks the row and writes its audit row
 * in the same transaction.
 */
import { and, eq, ne, sql } from "drizzle-orm";
import type { Deps } from "../context.js";
import type { Db } from "../db/index.js";
import { hackatimeAccounts, ledgerEntries, sessions, type User, users } from "../db/schema.js";
import { AUDIT, hasAuditEvent, recordAudit, userTarget } from "../lib/audit.js";
import { ApiError } from "../lib/errors.js";
import { canAccess, canReview, isAdmin } from "../lib/guards.js";
import type { RequestInfo } from "../lib/request.js";

const claimText = (claims: Record<string, unknown>, ...names: string[]): string => {
  for (const name of names) {
    const value = claims[name];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return "";
};

const ADDRESS_FIELDS = [
  ["street_address", "addressStreet"],
  ["locality", "addressCity"],
  ["region", "addressRegion"],
  ["postal_code", "addressPostalCode"],
  ["country", "addressCountry"],
] as const;

/** The OIDC `address` claim; a missing or street-less claim means "not shared", never "erase". */
function claimAddress(claims: Record<string, unknown>): Partial<User> {
  const claim = claims.address;
  if (!claim || typeof claim !== "object") return {};
  const out: Record<string, string> = {};
  for (const [name, field] of ADDRESS_FIELDS) out[field] = claimText(claim as Record<string, unknown>, name);
  return out.addressStreet ? (out as Partial<User>) : {};
}

export function isEligible(deps: Deps, claims: Record<string, unknown>): boolean {
  const status = claimText(claims, "verification_status").toLowerCase();
  return deps.config.hackclub.eligibleStatuses.map((s) => s.toLowerCase()).includes(status);
}

async function taken(db: Db, field: "email" | "slackId", value: string, exceptId?: number): Promise<boolean> {
  const column = field === "email" ? users.email : users.slackId;
  const where = exceptId ? and(eq(column, value), ne(users.id, exceptId)) : eq(column, value);
  return (await db.select({ id: users.id }).from(users).where(where).limit(1)).length > 0;
}

/**
 * Create or refresh the local user for a verified identity. Identity is the
 * `sub` claim; profile fields only ever come from Hack Club Auth.
 */
export async function syncUserFromClaims(deps: Deps, claims: Record<string, unknown>, req: RequestInfo | null): Promise<{ user: User; created: boolean }> {
  const subject = String(claims.sub);
  let email: string | null = claimText(claims, "email").toLowerCase() || null;
  const displayName = claimText(claims, "name", "preferred_username").slice(0, 150);
  let slackId: string | null = claimText(claims, "slack_id") || null;
  const verificationStatus = claimText(claims, "verification_status").slice(0, 32);
  const eligible = isEligible(deps, claims);
  const address = claimAddress(claims);

  return deps.db.transaction(async (tx) => {
    const [existing] = await tx.select().from(users).where(eq(users.hcaId, subject)).for("update");
    if (!existing) {
      // A recycled address must not block sign-in, nor steal another account's.
      if (email && (await taken(tx, "email", email))) email = null;
      if (slackId && (await taken(tx, "slackId", slackId))) slackId = null;
      const [user] = await tx
        .insert(users)
        .values({ hcaId: subject, email, displayName, slackId, verificationStatus, isEligible: eligible, ...address })
        .returning();
      await recordAudit(tx, AUDIT.ACCOUNT_CREATED, { actor: req ? user : null, req, target: userTarget(user!.id), metadata: { source: "hackclub_auth" } });
      return { user: user!, created: true };
    }
    const updates: Partial<User> = {};
    const candidates: [keyof User, string | null][] = [
      ["email", email],
      ["displayName", displayName],
      ["slackId", slackId],
      ["verificationStatus", verificationStatus],
      ...(Object.entries(address) as [keyof User, string][]),
    ];
    for (const [field, value] of candidates) {
      // A missing claim means "scope not granted", not "erase what we have".
      if (value === null || value === "" || existing[field] === value) continue;
      if ((field === "email" || field === "slackId") && (await taken(tx, field, value, existing.id))) continue;
      (updates as Record<string, unknown>)[field] = value;
    }
    if (existing.isEligible !== eligible) updates.isEligible = eligible;
    if (!Object.keys(updates).length) return { user: existing, created: false };
    const [user] = await tx.update(users).set(updates).where(eq(users.id, existing.id)).returning();
    await recordAudit(tx, AUDIT.ACCOUNT_UPDATED, { actor: user, req, target: userTarget(existing.id), metadata: { fields: Object.keys(updates).sort() } });
    return { user: user!, created: false };
  });
}

/**
 * Flag `user` as a reviewer if ysws.json lists them (`reviews.reviewers`),
 * once: if an admin ever changed this account's reviewer flag, theirs stands.
 */
export async function grantListedReviewer(deps: Deps, user: User, req: RequestInfo | null): Promise<User> {
  const listed = deps.config.spec.reviews.reviewers ?? [];
  if (user.isReviewer || !listed.length) return user;
  const ids = [user.slackId, (user.email ?? "").toLowerCase()].filter(Boolean) as string[];
  if (!ids.some((id) => listed.includes(id))) return user;
  if (await hasAuditEvent(deps.db, AUDIT.ACCOUNT_REVIEWER_CHANGED, userTarget(user.id))) return user;
  return setReviewer(deps, null, user.id, true, "listed in ysws.json (reviews.reviewers)", req);
}

async function lockUser(db: Db, id: number): Promise<User> {
  const [user] = await db.select().from(users).where(eq(users.id, id)).for("update");
  if (!user) throw new ApiError(404, "not_found", "Not found.");
  return user;
}

/** Change a user's role. `actor` null means the system (CLI). Admins can't change their own. */
export async function setRole(deps: Deps, actor: User | null, targetId: number, role: "user" | "admin", reason: string, req: RequestInfo | null): Promise<User> {
  if (actor && !isAdmin(actor)) throw new ApiError(403, "permission_denied", "Only admins can change roles.");
  if (actor && actor.id === targetId) throw new ApiError(409, "cannot_change_own_role", "Admins cannot change their own role.");
  return deps.db.transaction(async (tx) => {
    const target = await lockUser(tx, targetId);
    if (target.role === role) return target;
    const [updated] = await tx.update(users).set({ role }).where(eq(users.id, targetId)).returning();
    await recordAudit(tx, AUDIT.ACCOUNT_ROLE_CHANGED, {
      actor,
      req,
      target: userTarget(targetId),
      metadata: { from: target.role, to: role, reason },
      source: actor ? "web" : "system",
    });
    return updated!;
  });
}

export async function setReviewer(deps: Deps, actor: User | null, targetId: number, isReviewer: boolean, reason: string, req: RequestInfo | null): Promise<User> {
  return deps.db.transaction(async (tx) => {
    const target = await lockUser(tx, targetId);
    if (target.isReviewer === isReviewer) return target;
    const [updated] = await tx.update(users).set({ isReviewer }).where(eq(users.id, targetId)).returning();
    await recordAudit(tx, AUDIT.ACCOUNT_REVIEWER_CHANGED, {
      actor,
      req,
      target: userTarget(targetId),
      metadata: { from: target.isReviewer, to: isReviewer, reason },
      source: actor ? "web" : "system",
    });
    return updated!;
  });
}

/** Ban an account and drop its sessions at once. */
export async function banUser(deps: Deps, actor: User, targetId: number, reason: string, req: RequestInfo | null): Promise<User> {
  if (actor.id === targetId) throw new ApiError(403, "permission_denied", "Admins cannot ban themselves.");
  const updated = await deps.db.transaction(async (tx) => {
    const target = await lockUser(tx, targetId);
    if (target.isBanned) return target;
    const [row] = await tx.update(users).set({ isBanned: true, bannedReason: reason.trim().slice(0, 300) }).where(eq(users.id, targetId)).returning();
    await recordAudit(tx, AUDIT.ACCOUNT_BANNED, { actor, req, target: userTarget(targetId), metadata: { reason: row!.bannedReason } });
    return row!;
  });
  await deps.db.delete(sessions).where(eq(sessions.userId, targetId));
  return updated;
}

export async function unbanUser(deps: Deps, actor: User, targetId: number, req: RequestInfo | null): Promise<User> {
  return deps.db.transaction(async (tx) => {
    const target = await lockUser(tx, targetId);
    if (!target.isBanned) return target;
    const [row] = await tx.update(users).set({ isBanned: false, bannedReason: "" }).where(eq(users.id, targetId)).returning();
    await recordAudit(tx, AUDIT.ACCOUNT_UNBANNED, { actor, req, target: userTarget(targetId) });
    return row!;
  });
}

export async function balanceFor(db: Db, userId: number): Promise<number> {
  const [row] = await db.select({ total: sql<string>`coalesce(sum(${ledgerEntries.amount}), 0)` }).from(ledgerEntries).where(eq(ledgerEntries.userId, userId));
  return Number(row?.total ?? 0);
}

/** UserSerializer's fields. */
export function serializeUser(user: User) {
  return {
    id: user.id,
    hca_id: user.hcaId,
    display_name: user.displayName,
    email: user.email,
    slack_id: user.slackId,
    role: user.role,
    is_reviewer: user.isReviewer,
    is_eligible: user.isEligible,
    verification_status: user.verificationStatus,
    is_banned: user.isBanned,
    is_active: user.isActive,
    date_joined: user.dateJoined.toISOString(),
    last_login: user.lastLogin?.toISOString() ?? null,
  };
}

export function avatarUrl(deps: Deps, user: User): string {
  const base = deps.config.cachetBaseUrl;
  return base && user.slackId ? `${base}/users/${encodeURIComponent(user.slackId)}/r` : "";
}

/** The signed-in user as `GET /session` reports them, or null. */
export async function sessionUser(deps: Deps, user: User | null) {
  if (!user || !canAccess(user)) return null;
  const [account] = await deps.db.select({ token: hackatimeAccounts.accessToken }).from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, user.id));
  return {
    ...serializeUser(user),
    balance: await balanceFor(deps.db, user.id),
    avatar_url: avatarUrl(deps, user),
    can_review: canReview(user),
    is_admin: isAdmin(user),
    hackatime_connected: Boolean(account?.token),
  };
}
