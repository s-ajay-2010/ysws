/** Who may call what. Mirrors DRF's IsAuthenticated + IsActiveUser + IsAdminRole. */
import type { Context } from "hono";
import type { AppEnv } from "../context.js";
import type { User } from "../db/schema.js";
import { forbidden, unauthenticated } from "./errors.js";

export const isAdmin = (user: Pick<User, "role">): boolean => user.role === "admin";
export const canReview = (user: Pick<User, "role" | "isReviewer">): boolean => user.isReviewer || isAdmin(user);
export const canAccess = (user: Pick<User, "isActive" | "isBanned">): boolean => user.isActive && !user.isBanned;

/** The signed-in, active, unbanned user, or a 403. */
export function requireUser(c: Context<AppEnv>): User {
  const user = c.get("user");
  if (!user) throw unauthenticated();
  if (!canAccess(user)) throw forbidden("This account is banned or disabled.", "account_disabled");
  return user;
}

/** The admin role check: a signed-in admin, or a 403. */
export function requireAdmin(c: Context<AppEnv>): User {
  const user = requireUser(c);
  if (!isAdmin(user)) throw forbidden();
  return user;
}
