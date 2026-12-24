/**
 * Server-side sessions and CSRF protection.
 *
 * * `sessionid` cookie: a random token (HttpOnly, SameSite=Lax). The table
 *   stores only its SHA-256, so a database leak doesn't leak live sessions.
 *   Signing in rotates it, so a token planted before sign-in is worthless.
 * * `csrftoken` cookie: HttpOnly, like the Django backend's. Scripts learn the
 *   token from `GET /api/v1/session`; every unsafe request must echo it in
 *   `X-CSRFToken`, and its `Origin` (or `Referer` over HTTPS) must be ours or
 *   a trusted origin.
 */
import { and, eq, gt } from "drizzle-orm";
import type { Context, MiddlewareHandler } from "hono";
import { deleteCookie, getCookie, setCookie } from "hono/cookie";
import type { AppEnv } from "../context.js";
import { sessions, users } from "../db/schema.js";
import { randomToken, safeEqual, sha256 } from "./crypto.js";

export const SESSION_COOKIE = "sessionid";
export const CSRF_COOKIE = "csrftoken";
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS", "TRACE"]);

export class Session {
  private dirty = false;
  private destroyed = false;
  private staleId: string | null = null;

  constructor(
    private token: string | null,
    private data: Record<string, unknown>,
    public userId: number | null,
  ) {}

  get<T = unknown>(key: string): T | undefined {
    return this.data[key] as T | undefined;
  }
  set(key: string, value: unknown): void {
    this.data[key] = value;
    this.dirty = true;
  }
  pop<T = unknown>(key: string): T | undefined {
    const value = this.data[key] as T | undefined;
    if (key in this.data) {
      delete this.data[key];
      this.dirty = true;
    }
    return value;
  }

  /** Sign `userId` in under a brand-new token. */
  login(userId: number): void {
    if (this.token) this.staleId = sha256(this.token);
    this.token = null;
    this.userId = userId;
    this.dirty = true;
  }

  /** Sign out and forget everything. */
  destroy(): void {
    this.destroyed = true;
  }

  /** Flash messages for the next `GET /session` (as Django's messages do). */
  flash(level: "success" | "error" | "info", text: string): void {
    const messages = (this.get<{ level: string; text: string }[]>("_messages") ?? []).concat({ level, text });
    this.set("_messages", messages);
  }

  async persist(c: Context<AppEnv>): Promise<void> {
    const { db, config } = c.get("deps");
    const secure = config.sessionCookieSecure;
    if (this.destroyed) {
      if (this.token) await db.delete(sessions).where(eq(sessions.id, sha256(this.token)));
      if (this.staleId) await db.delete(sessions).where(eq(sessions.id, this.staleId));
      deleteCookie(c, SESSION_COOKIE, { path: "/", secure, httpOnly: true, sameSite: "Lax" });
      return;
    }
    if (!this.dirty) return;
    if (this.staleId) await db.delete(sessions).where(eq(sessions.id, this.staleId));
    this.token ??= randomToken(32);
    const expiresAt = new Date(Date.now() + config.sessionCookieAge * 1000);
    const row = { id: sha256(this.token), userId: this.userId, data: this.data, expiresAt };
    await db.insert(sessions).values(row).onConflictDoUpdate({ target: sessions.id, set: { userId: row.userId, data: row.data, expiresAt } });
    setCookie(c, SESSION_COOKIE, this.token, { path: "/", httpOnly: true, secure, sameSite: "Lax", maxAge: config.sessionCookieAge });
  }
}

/** Load the session and the signed-in user; save the session afterwards. */
export const sessionMiddleware: MiddlewareHandler<AppEnv> = async (c, next) => {
  const { db } = c.get("deps");
  const token = getCookie(c, SESSION_COOKIE) ?? null;
  let session = new Session(null, {}, null);
  if (token && token.length <= 128) {
    const [row] = await db
      .select()
      .from(sessions)
      .where(and(eq(sessions.id, sha256(token)), gt(sessions.expiresAt, new Date())))
      .limit(1);
    if (row) session = new Session(token, { ...row.data }, row.userId);
  }
  c.set("session", session);
  let user = null;
  if (session.userId) {
    [user] = await db.select().from(users).where(eq(users.id, session.userId)).limit(1);
  }
  c.set("user", user ?? null);
  await next();
  await session.persist(c);
};

/** The CSRF token for this browser, issuing one when there is none. */
export function csrfToken(c: Context<AppEnv>, rotate = false): string {
  let token = rotate ? undefined : getCookie(c, CSRF_COOKIE);
  if (!token || !/^[A-Za-z0-9_-]{32,64}$/.test(token)) {
    token = randomToken(32);
    setCookie(c, CSRF_COOKIE, token, {
      path: "/",
      httpOnly: true,
      secure: c.get("deps").config.csrfCookieSecure,
      sameSite: "Lax",
      maxAge: 365 * 24 * 3600,
    });
  }
  return token;
}

function sameOrigin(candidate: string, allowed: string[]): boolean {
  try {
    const origin = new URL(candidate).origin;
    return allowed.some((a) => a.replace(/\/+$/, "") === origin);
  } catch {
    return false;
  }
}

/** Reject unsafe requests without a matching token and a trusted origin. */
export function csrfMiddleware(exempt: (path: string) => boolean): MiddlewareHandler<AppEnv> {
  return async (c, next) => {
    if (SAFE_METHODS.has(c.req.method) || exempt(c.req.path)) return next();
    const { config } = c.get("deps");
    const req = c.get("req");
    const trusted = [req.origin, ...config.csrfTrustedOrigins, ...config.corsAllowedOrigins];
    const origin = c.req.header("origin");
    const refuse = (reason: string) => c.json({ detail: `CSRF Failed: ${reason}`, code: "csrf_failed" }, 403);
    if (origin) {
      if (!sameOrigin(origin, trusted)) return refuse("Origin checking failed.");
    } else if (req.secure) {
      const referer = c.req.header("referer");
      if (!referer) return refuse("Referer checking failed - no Referer.");
      if (!sameOrigin(referer, trusted)) return refuse("Referer checking failed.");
    }
    const header = c.req.header("x-csrftoken") ?? c.req.header("x-csrf-token") ?? "";
    if (!safeEqual(header, getCookie(c, CSRF_COOKIE) ?? "")) return refuse("CSRF token missing or incorrect.");
    return next();
  };
}
