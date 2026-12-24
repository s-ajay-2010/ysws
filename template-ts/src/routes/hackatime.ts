/** Linking a Hackatime account (OAuth + PKCE) and reading its projects. */
import { eq } from "drizzle-orm";
import { Hono } from "hono";
import type { AppEnv } from "../context.js";
import { hackatimeAccounts } from "../db/schema.js";
import { AUDIT, tryRecordAudit } from "../lib/audit.js";
import { pkcePair, randomToken, safeEqual } from "../lib/crypto.js";
import { ApiError, notFound } from "../lib/errors.js";
import { requireUser } from "../lib/guards.js";
import { rateLimit } from "../lib/ratelimit.js";
import { safeNext } from "../lib/redirect.js";
import { authorizationUrl, completeConnection, disconnect, fetchStats, HackatimeError, IdentityInUse, linkedAccount, listProjects, NotLinked, serializeAccount } from "../services/hackatime.js";

export const hackatimeRoutes = new Hono<AppEnv>();
const S = { state: "hackatime.state", verifier: "hackatime.verifier", next: "hackatime.next" };

const signInFirst = () => new ApiError(401, "unauthenticated", "Sign in first.");

hackatimeRoutes.get("/connect", rateLimit("hackatime_connect"), async (c) => {
  if (!c.get("user")) throw signInFirst();
  requireUser(c);
  const deps = c.get("deps");
  const session = c.get("session");
  const next = safeNext(c.req.query("next"), c.get("req"), deps.config, false);
  const { verifier, challenge } = pkcePair();
  const state = randomToken(32);
  let url: string;
  try {
    url = authorizationUrl(deps, state, challenge);
  } catch (err) {
    if (!(err instanceof HackatimeError)) throw err;
    if (next) {
      session.flash("error", err.message);
      return c.redirect(next, 302);
    }
    return c.json({ detail: err.message, code: err.code }, 503);
  }
  session.set(S.state, state);
  session.set(S.verifier, verifier);
  if (next) session.set(S.next, next);
  else session.pop(S.next);
  return c.redirect(url, 302);
});

hackatimeRoutes.get("/callback", rateLimit("hackatime_callback"), async (c) => {
  if (!c.get("user")) throw signInFirst();
  const user = requireUser(c);
  const deps = c.get("deps");
  const req = c.get("req");
  const session = c.get("session");
  const expected = session.pop<string>(S.state) ?? "";
  const verifier = session.pop<string>(S.verifier) ?? "";
  const next = safeNext(session.pop<string>(S.next), req, deps.config, false);

  const fail = async (code: string, message: string) => {
    await tryRecordAudit(deps.db, AUDIT.HACKATIME_CONNECTION_FAILED, { actor: user, req, metadata: { reason: code } });
    // A page started this attempt: go back there with the reason.
    if (next) {
      session.flash("error", message);
      return c.redirect(next, 302);
    }
    return c.json({ detail: message, code }, 400);
  };

  if (c.req.query("error")) return fail("oauth_error", "Hackatime denied the connection.");
  const code = c.req.query("code") ?? "";
  const state = c.req.query("state") ?? "";
  if (!code || !state) return fail("bad_request", "Missing code or state.");
  if (!safeEqual(state, expected)) return fail("state_mismatch", "This connection attempt expired.");
  try {
    await completeConnection(deps, user, code, verifier, req);
  } catch (err) {
    if (err instanceof IdentityInUse) return fail("identity_in_use", "That Hackatime account is already connected to another account.");
    if (err instanceof HackatimeError) return fail("connection_failed", "Hackatime connection failed.");
    throw err;
  }
  if (next) {
    session.flash("success", "Hackatime is connected.");
    return c.redirect(next, 302);
  }
  return c.redirect(deps.config.authPostLoginRedirect, 302);
});

hackatimeRoutes.get("/account", async (c) => {
  const user = requireUser(c);
  const [account] = await c.get("deps").db.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, user.id));
  if (!account) throw notFound();
  return c.json(serializeAccount(account));
});

hackatimeRoutes.post("/disconnect", async (c) => {
  const user = requireUser(c);
  await disconnect(c.get("deps"), user, c.get("req"));
  return c.body(null, 204);
});

hackatimeRoutes.get("/projects", rateLimit("hackatime_sync"), async (c) => {
  const user = requireUser(c);
  try {
    return c.json(await listProjects(c.get("deps"), user.id));
  } catch (err) {
    if (err instanceof NotLinked) throw new ApiError(409, "hackatime_not_linked", "Connect Hackatime first.");
    if (err instanceof HackatimeError) throw new ApiError(503, "hackatime_unavailable", "Hackatime isn't answering right now.");
    throw err;
  }
});

hackatimeRoutes.post("/sync", rateLimit("hackatime_sync"), async (c) => {
  const user = requireUser(c);
  const deps = c.get("deps");
  try {
    const { account, token } = await linkedAccount(deps, user.id);
    if (!account.hackatimeUserId) throw new NotLinked("The linked account has no Hackatime user id; link it again.");
    const stats = await fetchStats(deps, token, account.hackatimeUserId, []);
    const projects = (await listProjects(deps, user.id)).map((p) => p.name);
    return c.json({ languages: stats.languages, total_seconds: stats.totalSeconds, projects });
  } catch (err) {
    if (err instanceof NotLinked) throw new ApiError(404, "not_linked", err.message);
    if (err instanceof HackatimeError) throw new ApiError(502, "sync_failed", "Hackatime is unavailable.");
    throw err;
  }
});
