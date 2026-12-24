/**
 * Fixed-window rate limits, counted in Postgres so every server process shares
 * them. The bucket is the signed-in user, or a hashed client IP (IPv6 by /64),
 * so the table never stores a raw address. A database hiccup lets the request
 * through rather than taking the site down.
 */
import { createHash } from "node:crypto";
import { isIPv6 } from "node:net";
import { sql } from "drizzle-orm";
import type { MiddlewareHandler } from "hono";
import type { AppEnv } from "../context.js";
import type { Db } from "../db/index.js";

/** (requests, window in seconds). In code, so a stray env var can't switch one off. */
export const RATE_LIMITS = {
  auth_login: [20, 3600],
  auth_callback: [60, 3600],
  auth_logout: [60, 3600],
  me_write: [60, 3600],
  user_list: [120, 3600],
  hackatime_connect: [20, 3600],
  hackatime_callback: [60, 3600],
  hackatime_sync: [60, 3600],
  project_ship: [30, 3600],
  project_check: [60, 3600],
  shop_order: [30, 3600],
  api_default: [600, 3600],
} as const satisfies Record<string, readonly [number, number]>;

export type Scope = keyof typeof RATE_LIMITS;

export function identityFor(userId: number | null, ip: string | null): string {
  if (userId) return `user:${userId}`;
  if (!ip) return "anon:unknown";
  let bucket = ip;
  if (isIPv6(ip)) {
    // One IPv6 client usually holds a whole /64.
    const full = expandIPv6(ip);
    bucket = `${full.slice(0, 4).join(":")}::/64`;
  }
  return `ip:${createHash("sha256").update(bucket).digest("hex").slice(0, 32)}`;
}

function expandIPv6(ip: string): string[] {
  const [head = "", tail = ""] = ip.split("::");
  const h = head ? head.split(":") : [];
  const t = tail ? tail.split(":") : [];
  const fill = ip.includes("::") ? Array(8 - h.length - t.length).fill("0") : [];
  return [...h, ...fill, ...t].map((part) => part.toLowerCase());
}

export interface RateLimitResult { allowed: boolean; limit: number; remaining: number; retryAfter: number }

export async function checkRateLimit(db: Db, scope: Scope, identity: string): Promise<RateLimitResult> {
  const [limit, window] = RATE_LIMITS[scope];
  const key = `rl:${scope}:${identity}`;
  try {
    const result = await db.execute<{ count: number; retry_after: number }>(sql`
      INSERT INTO rate_limits (key, count, window_ends)
      VALUES (${key}, 1, now() + make_interval(secs => ${window}))
      ON CONFLICT (key) DO UPDATE SET
        count = CASE WHEN rate_limits.window_ends <= now() THEN 1 ELSE rate_limits.count + 1 END,
        window_ends = CASE WHEN rate_limits.window_ends <= now()
          THEN now() + make_interval(secs => ${window}) ELSE rate_limits.window_ends END
      RETURNING count, GREATEST(1, CEIL(EXTRACT(EPOCH FROM window_ends - now())))::int AS retry_after`);
    if (Math.random() < 0.01) {
      await db.execute(sql`DELETE FROM rate_limits WHERE window_ends < now() - interval '1 day'`);
    }
    const row = (result as unknown as { rows: { count: number; retry_after: number }[] }).rows[0]!;
    const count = Number(row.count);
    if (count > limit) return { allowed: false, limit, remaining: 0, retryAfter: Number(row.retry_after) };
    return { allowed: true, limit, remaining: Math.max(0, limit - count), retryAfter: 0 };
  } catch (err) {
    console.warn(`rate limit store unavailable; allowing request (${scope}): ${(err as Error).message}`);
    return { allowed: true, limit, remaining: limit, retryAfter: 0 };
  }
}

/** Count the request against `scope`; 429 with Retry-After once it's spent. */
export function rateLimit(scope: Scope): MiddlewareHandler<AppEnv> {
  return async (c, next) => {
    const user = c.get("user");
    const result = await checkRateLimit(c.get("deps").db, scope, identityFor(user?.id ?? null, c.get("req").ip));
    if (!result.allowed) {
      return c.json({ detail: "Too many attempts. Please wait and try again.", code: "rate_limited" }, 429, {
        "Retry-After": String(result.retryAfter),
        "X-RateLimit-Limit": String(result.limit),
        "X-RateLimit-Remaining": "0",
      });
    }
    await next();
  };
}
