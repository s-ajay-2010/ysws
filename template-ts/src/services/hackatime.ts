/**
 * Hackatime: OAuth linking (PKCE), the encrypted access token, and reading a
 * user's projects and stats. One Hackatime identity backs one account, and
 * disconnecting keeps the identity, so it stays claimed.
 */
import { and, eq, ne } from "drizzle-orm";
import type { Deps } from "../context.js";
import { type HackatimeAccount, hackatimeAccounts, type User } from "../db/schema.js";
import { AUDIT, recordAudit, userTarget } from "../lib/audit.js";
import { fetchWithTimeout, UpstreamError } from "../lib/http.js";
import type { RequestInfo } from "../lib/request.js";

export const SCOPES = ["profile", "read"];

export class HackatimeError extends UpstreamError {}
export class IdentityInUse extends Error {}
export class NotLinked extends Error {}

async function request(deps: Deps, path: string, opts: { token?: string; method?: string; params?: Record<string, string>; form?: Record<string, string> } = {}): Promise<unknown> {
  const url = new URL(`${deps.config.hackatime.apiBase}${path}`);
  for (const [k, v] of Object.entries(opts.params ?? {})) url.searchParams.set(k, v);
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.token) headers.Authorization = `Bearer ${opts.token}`;
  let body: URLSearchParams | undefined;
  if (opts.form) {
    body = new URLSearchParams(opts.form);
    headers["Content-Type"] = "application/x-www-form-urlencoded";
  }
  let response: Response;
  try {
    response = await fetchWithTimeout(url.toString(), { method: opts.method ?? "GET", headers, body, timeoutMs: deps.config.hackatime.timeoutMs });
  } catch {
    throw new HackatimeError("unavailable", "Hackatime is unreachable.");
  }
  if (response.status >= 400) throw new HackatimeError("request_failed", "Hackatime rejected the request.", response.status);
  try {
    return await response.json();
  } catch {
    throw new HackatimeError("invalid_response", "Hackatime returned invalid JSON.");
  }
}

export function authorizationUrl(deps: Deps, state: string, codeChallenge: string): string {
  const hk = deps.config.hackatime;
  if (!hk.clientId) throw new HackatimeError("not_configured", "Hackatime sign-in is not configured.");
  const url = new URL(`${hk.apiBase}/oauth/authorize`);
  const params = { client_id: hk.clientId, redirect_uri: hk.redirectUri, response_type: "code", scope: SCOPES.join(" "), state, code_challenge: codeChallenge, code_challenge_method: "S256" };
  for (const [k, v] of Object.entries(params)) url.searchParams.set(k, v);
  return url.toString();
}

async function exchangeCode(deps: Deps, code: string, verifier: string): Promise<{ accessToken: string; scope: string }> {
  const hk = deps.config.hackatime;
  const form: Record<string, string> = { client_id: hk.clientId, code, redirect_uri: hk.redirectUri, grant_type: "authorization_code" };
  if (hk.clientSecret) form.client_secret = hk.clientSecret;
  if (verifier) form.code_verifier = verifier;
  const data = (await request(deps, "/oauth/token", { method: "POST", form })) as Record<string, unknown> | null;
  if (!data || typeof data.access_token !== "string" || !data.access_token) throw new HackatimeError("invalid_response", "Hackatime returned no access token.");
  return { accessToken: data.access_token, scope: String(data.scope ?? "") };
}

/** Exchange the code, then store the linked account (token encrypted). */
export async function completeConnection(deps: Deps, user: User, code: string, verifier: string, req: RequestInfo | null): Promise<HackatimeAccount> {
  const tokens = await exchangeCode(deps, code, verifier);
  const profile = (await request(deps, "/api/v1/authenticated/me", { token: tokens.accessToken })) as Record<string, unknown> | null;
  if (!profile || typeof profile !== "object") throw new HackatimeError("invalid_response", "Hackatime returned an invalid profile.");
  const hackatimeId = String(profile.id ?? "");
  try {
    return await deps.db.transaction(async (tx) => {
      if (hackatimeId) {
        const others = await tx
          .select({ id: hackatimeAccounts.id })
          .from(hackatimeAccounts)
          .where(and(eq(hackatimeAccounts.hackatimeUserId, hackatimeId), ne(hackatimeAccounts.userId, user.id)))
          .limit(1);
        if (others.length) throw new IdentityInUse();
      }
      await tx.insert(hackatimeAccounts).values({ userId: user.id }).onConflictDoNothing();
      const [account] = await tx.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, user.id)).for("update");
      // Swapping identities would free the old one for another account.
      if (account!.hackatimeUserId && hackatimeId && hackatimeId !== account!.hackatimeUserId) throw new IdentityInUse();
      const trust = profile.trust_factor;
      const [saved] = await tx
        .update(hackatimeAccounts)
        .set({
          hackatimeUserId: hackatimeId || account!.hackatimeUserId,
          accessToken: deps.enc.encrypt(tokens.accessToken),
          scopes: tokens.scope.slice(0, 256),
          githubUsername: String(profile.github_username || account!.githubUsername).slice(0, 128),
          slackId: String(profile.slack_id || account!.slackId).slice(0, 64),
          trustLevel: String((trust && typeof trust === "object" && (trust as Record<string, unknown>).trust_level) || account!.trustLevel).slice(0, 32),
          updatedAt: new Date(),
        })
        .where(eq(hackatimeAccounts.id, account!.id))
        .returning();
      await recordAudit(tx, AUDIT.HACKATIME_CONNECTED, { actor: user, req, target: userTarget(user.id), metadata: { hackatime_user_id: saved!.hackatimeUserId, scopes: saved!.scopes } });
      return saved!;
    });
  } catch (err) {
    // Two callbacks for the same identity raced past the check above.
    if ((err as { code?: string }).code === "23505" || (err as { cause?: { code?: string } }).cause?.code === "23505") throw new IdentityInUse();
    throw err;
  }
}

/** Drop the token but keep the identity, so no other account can claim it. */
export async function disconnect(deps: Deps, user: User, req: RequestInfo | null): Promise<void> {
  const updated = await deps.db
    .update(hackatimeAccounts)
    .set({ accessToken: "", scopes: "", updatedAt: new Date() })
    .where(and(eq(hackatimeAccounts.userId, user.id), ne(hackatimeAccounts.accessToken, "")))
    .returning({ id: hackatimeAccounts.id });
  if (updated.length) await recordAudit(deps.db, AUDIT.HACKATIME_DISCONNECTED, { actor: user, req, target: userTarget(user.id) });
}

export async function linkedAccount(deps: Deps, userId: number): Promise<{ account: HackatimeAccount; token: string }> {
  const [account] = await deps.db.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, userId));
  if (!account || !account.accessToken) throw new NotLinked("No Hackatime account is linked.");
  return { account, token: deps.enc.decrypt(account.accessToken) };
}

export interface HackatimeProject { name: string; total_seconds: number }

/** The user's Hackatime projects with time since HACKATIME_START_DATE, most time first. */
export async function listProjects(deps: Deps, userId: number): Promise<HackatimeProject[]> {
  const { token } = await linkedAccount(deps, userId);
  const since = deps.config.hackatime.startDate;
  const data = (await request(deps, "/api/v1/authenticated/projects", { token, params: since ? { start_date: since } : {} })) as Record<string, unknown> | null;
  const raw = data && Array.isArray(data.projects) ? data.projects : [];
  const out: HackatimeProject[] = [];
  for (const p of raw) {
    if (!p || typeof p !== "object") continue;
    const { name, total_seconds } = p as Record<string, unknown>;
    if (typeof name !== "string" || !name.trim()) continue;
    out.push({ name, total_seconds: typeof total_seconds === "number" && total_seconds > 0 ? Math.floor(total_seconds) : 0 });
  }
  return out.sort((a, b) => b.total_seconds - a.total_seconds || a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
}

/** Coding time and per-language seconds for some of one user's Hackatime projects. */
export async function fetchStats(deps: Deps, token: string, hackatimeUserId: string, projects: string[]): Promise<{ languages: Record<string, number>; totalSeconds: number | null }> {
  if (projects.some((name) => name.includes(","))) throw new HackatimeError("invalid_request", "A project name contains a comma.");
  const params: Record<string, string> = { features: "languages" };
  if (projects.length) params.filter_by_project = projects.join(",");
  if (deps.config.hackatime.startDate) params.start_date = deps.config.hackatime.startDate;
  const data = (await request(deps, `/api/v1/users/${encodeURIComponent(hackatimeUserId)}/stats`, { token, params })) as Record<string, unknown> | null;
  const body = data && typeof data === "object" ? data : {};
  const payload = (body.data && typeof body.data === "object" ? body.data : body) as Record<string, unknown>;
  const languages: Record<string, number> = {};
  for (const entry of Array.isArray(payload.languages) ? payload.languages : []) {
    const { name, total_seconds } = (entry ?? {}) as Record<string, unknown>;
    if (typeof name === "string" && typeof total_seconds === "number") languages[name] = total_seconds;
  }
  return { languages, totalSeconds: typeof payload.total_seconds === "number" ? Math.floor(payload.total_seconds) : null };
}

export function serializeAccount(account: HackatimeAccount) {
  return {
    id: account.id,
    hackatime_user_id: account.hackatimeUserId,
    scopes: account.scopes,
    github_username: account.githubUsername,
    trust_level: account.trustLevel,
    has_token: Boolean(account.accessToken),
    created_at: account.createdAt.toISOString(),
    updated_at: account.updatedAt.toISOString(),
  };
}
