/** Sign-in with Hack Club Auth (OIDC + PKCE) and sign-out. */
import { eq } from "drizzle-orm";
import { Hono } from "hono";
import type { AppEnv } from "../context.js";
import { users } from "../db/schema.js";
import { AUDIT, recordAudit, tryRecordAudit } from "../lib/audit.js";
import { pkcePair, randomToken, safeEqual } from "../lib/crypto.js";
import { canAccess } from "../lib/guards.js";
import { rateLimit } from "../lib/ratelimit.js";
import { safeNext } from "../lib/redirect.js";
import { csrfToken } from "../lib/session.js";
import { grantListedReviewer, syncUserFromClaims } from "../services/accounts.js";
import { authenticateCode, authorizationUrl, OIDCError } from "../services/oidc.js";

export const authRoutes = new Hono<AppEnv>();

const S = { state: "auth.state", nonce: "auth.nonce", verifier: "auth.verifier", next: "auth.next", started: "auth.started_at" };

authRoutes.get("/login", rateLimit("auth_login"), async (c) => {
  const { config, db } = c.get("deps");
  const req = c.get("req");
  const next = safeNext(c.req.query("next"), req, config) ?? config.authPostLoginRedirect;
  const { verifier, challenge } = pkcePair();
  const state = randomToken(32);
  const nonce = randomToken(32);
  let url: string;
  try {
    url = await authorizationUrl(config, { state, nonce, codeChallenge: challenge });
  } catch (err) {
    const e = err instanceof OIDCError ? err : new OIDCError("provider_misconfigured", "Sign-in is not configured.");
    await tryRecordAudit(db, AUDIT.AUTH_LOGIN_FAILED, { req, metadata: { reason: e.code } });
    return c.json({ detail: e.message, code: e.code }, e.code === "provider_unavailable" ? 503 : 500);
  }
  const session = c.get("session");
  session.set(S.state, state);
  session.set(S.nonce, nonce);
  session.set(S.verifier, verifier);
  session.set(S.next, next);
  session.set(S.started, Math.floor(Date.now() / 1000));
  return c.redirect(url, 302);
});

authRoutes.get("/callback", rateLimit("auth_callback"), async (c) => {
  const deps = c.get("deps");
  const { config, db } = deps;
  const req = c.get("req");
  const session = c.get("session");
  const expectedState = session.pop<string>(S.state) ?? "";
  const nonce = session.pop<string>(S.nonce) ?? "";
  const verifier = session.pop<string>(S.verifier) ?? "";
  const next = safeNext(session.pop<string>(S.next), req, config) ?? config.authPostLoginRedirect;
  const startedAt = session.pop<number>(S.started);

  const fail = async (code: string, detail: string, status: 400 | 403 | 503) => {
    await tryRecordAudit(db, AUDIT.AUTH_LOGIN_FAILED, { req, metadata: { reason: code } });
    return c.json({ detail, code }, status);
  };

  // The provider refused before any token existed; never echo its text.
  if (c.req.query("error")) return fail("provider_error", "Hack Club Auth refused the sign-in. Please try again.", 400);
  if (!safeEqual(expectedState, c.req.query("state") ?? "")) return fail("invalid_state", "This sign-in link is invalid or has expired. Please start again.", 400);
  if (startedAt && Math.floor(Date.now() / 1000) - startedAt > config.hackclub.stateTtl) return fail("state_expired", "This sign-in took too long. Please start again.", 400);
  const code = c.req.query("code") ?? "";
  if (!code) return fail("missing_code", "Hack Club Auth did not return a code.", 400);

  let claims: Record<string, unknown>;
  try {
    claims = await authenticateCode(config, code, verifier, nonce);
  } catch (err) {
    if (!(err instanceof OIDCError)) throw err;
    return fail(err.code, err.message, err.code === "provider_unavailable" ? 503 : 400);
  }

  if (!config.allowSignups) {
    const known = await db.select({ id: users.id }).from(users).where(eq(users.hcaId, String(claims.sub))).limit(1);
    if (!known.length) {
      await tryRecordAudit(db, AUDIT.AUTH_SIGNUP_BLOCKED, { req, metadata: { reason: "signups_closed" } });
      return c.json({ detail: "Sign-ups are closed right now. Existing accounts can still sign in.", code: "signup_disabled" }, 403);
    }
  }

  let { user, created } = await syncUserFromClaims(deps, claims, req).catch(async (err) => {
    // Two tabs racing the very first sign-in: the other one created the row.
    const [row] = await db.select().from(users).where(eq(users.hcaId, String(claims.sub)));
    if (!row) throw err;
    return { user: row, created: false };
  });
  if (!user.isActive) return fail("account_disabled", "This account has been disabled.", 403);
  if (!canAccess(user)) return fail("account_banned", "This account has been banned.", 403);
  user = await grantListedReviewer(deps, user, req);

  // A brand-new session token and CSRF token: nothing from before sign-in survives.
  session.login(user.id);
  session.set("auth_at", Math.floor(Date.now() / 1000));
  csrfToken(c, true);
  await db.update(users).set({ lastLogin: new Date() }).where(eq(users.id, user.id));
  await recordAudit(db, AUDIT.AUTH_LOGIN_SUCCEEDED, { actor: user, req, metadata: { new_account: created } });
  return c.redirect(next, 302);
});

authRoutes.post("/logout", rateLimit("auth_logout"), async (c) => {
  const user = c.get("user");
  if (user) await recordAudit(c.get("deps").db, AUDIT.AUTH_LOGOUT, { actor: user, req: c.get("req") });
  c.get("session").destroy();
  return c.body(null, 204);
});
