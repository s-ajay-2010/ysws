/**
 * Test harness: an in-process Postgres (PGlite) with the real migrations, the
 * real app, and a stubbed `fetch` for Hack Club Auth, Hackatime, GitHub and Ari.
 */
import { PGlite } from "@electric-sql/pglite";
import { sql } from "drizzle-orm";
import { drizzle } from "drizzle-orm/pglite";
import { migrate } from "drizzle-orm/pglite/migrator";
import { vi } from "vitest";
import { createApp } from "../src/app.js";
import { loadConfig } from "../src/config.js";
import type { Deps } from "../src/context.js";
import type { Db } from "../src/db/index.js";
import * as schema from "../src/db/schema.js";
import { type User, users } from "../src/db/schema.js";
import { Encryptor, randomToken, sha256 } from "../src/lib/crypto.js";
import { clearOidcCaches } from "../src/services/oidc.js";
import { parseSpec } from "../src/spec.js";

export const TEST_KEY = "g7XKZaWblUs0DV5ZhKiSOVIRpEhjnSOrIdaZF-9OqR4=";

export const BASE_ENV: Record<string, string> = {
  DATABASE_URL: "postgres://unused",
  FIELD_ENCRYPTION_KEYS: TEST_KEY,
  HACKCLUB_ISSUER: "https://auth.test",
  HACKCLUB_CLIENT_ID: "client-123",
  HACKCLUB_CLIENT_SECRET: "client-secret",
  HACKCLUB_REDIRECT_URI: "http://localhost/api/v1/auth/callback",
  HACKATIME_API_BASE: "https://hackatime.test",
  HACKATIME_CLIENT_ID: "ht-client",
  HACKATIME_CLIENT_SECRET: "ht-secret",
  HACKATIME_REDIRECT_URI: "http://localhost/api/v1/hackatime/callback",
  GITHUB_API_BASE: "https://github-api.test",
  ARI_API_BASE: "https://ari.test",
  ARI_PROGRAM_ID: "prog-1",
  ARI_SIGNING_SECRET: "ari-signing",
  ARI_WEBHOOK_SECRET: "ari-webhook",
  CURRENCY_PER_HOUR: "10",
  PROGRAM_NAME: "Test Ship",
};

export interface TestEnv {
  app: ReturnType<typeof createApp>;
  db: Db;
  deps: Deps;
  pg: PGlite;
}

export async function createTestEnv(env: Record<string, string> = {}, specData: unknown = {}): Promise<TestEnv> {
  const pg = new PGlite();
  const db = drizzle(pg, { schema }) as unknown as Db;
  await migrate(drizzle(pg), { migrationsFolder: new URL("../drizzle", import.meta.url).pathname });
  const config = loadConfig({ ...BASE_ENV, ...env }, parseSpec(specData));
  const deps: Deps = { db, config, enc: new Encryptor(config.encryptionKeys) };
  clearOidcCaches();
  return { app: createApp(deps, { siteDir: "/nonexistent" }), db, deps, pg };
}

export async function resetDb(db: Db): Promise<void> {
  // TRUNCATE doesn't fire the append-only row triggers.
  await db.execute(sql`TRUNCATE users, sessions, hackatime_accounts, projects, hackatime_links, reviews, ari_deliveries,
    ledger_entries, shop_items, orders, audit_events, rate_limits RESTART IDENTITY CASCADE`);
}

let counter = 0;
export async function makeUser(db: Db, attrs: Partial<typeof users.$inferInsert> = {}): Promise<User> {
  counter += 1;
  const [user] = await db
    .insert(users)
    .values({ hcaId: `hca-${counter}`, email: `user${counter}@example.com`, slackId: `U0TEST${counter}`, displayName: `User ${counter}`, ...attrs })
    .returning();
  return user!;
}

export interface Client { cookie: string; csrf: string; user?: User }

/** A browser with a CSRF cookie and, given a user, a signed-in session. */
export async function client(db: Db, user?: User): Promise<Client> {
  const csrf = randomToken(32);
  let cookie = `csrftoken=${csrf}`;
  if (user) {
    const token = randomToken(32);
    await db.insert(schema.sessions).values({ id: sha256(token), userId: user.id, data: {}, expiresAt: new Date(Date.now() + 3600_000) });
    cookie += `; sessionid=${token}`;
  }
  return { cookie, csrf, user };
}

/** A Response whose JSON body tests may poke at freely. */
export type ApiResponse = Omit<Response, "json"> & { json(): Promise<any> };

/** A raw request (any URL, method and headers). */
export const rawRequest = (env: TestEnv, url: string, init: RequestInit): Promise<ApiResponse> => Promise.resolve(env.app.request(url, init));

export async function call(
  env: TestEnv,
  method: string,
  path: string,
  opts: { client?: Client; body?: unknown; headers?: Record<string, string>; csrf?: boolean } = {},
): Promise<ApiResponse> {
  const headers: Record<string, string> = { Host: "localhost", ...opts.headers };
  if (opts.client) headers.Cookie = opts.client.cookie;
  if (opts.client && opts.csrf !== false && method !== "GET") headers["X-CSRFToken"] = opts.client.csrf;
  let body: string | undefined;
  if (opts.body !== undefined) {
    body = typeof opts.body === "string" ? opts.body : JSON.stringify(opts.body);
    headers["Content-Type"] = "application/json";
  }
  return env.app.request(`http://localhost${path}`, { method, headers, body });
}

/** Cookies a response set, by name. */
export function setCookies(res: { headers: Headers }): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of res.headers.getSetCookie()) {
    const [pair] = line.split(";");
    const [name, ...rest] = pair!.split("=");
    out[name!.trim()] = rest.join("=");
  }
  return out;
}

type Handler = (url: URL, init: RequestInit) => Response | Promise<Response>;

/** Stub `fetch` with handlers keyed by "METHOD origin+path"; unknown calls fail loudly. */
export function stubFetch(routes: Record<string, Handler>) {
  const calls: { method: string; url: URL; body: string }[] = [];
  const mock = vi.fn(async (input: string | URL | Request, init: RequestInit = {}) => {
    const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url);
    const method = (init.method ?? "GET").toUpperCase();
    const body = init.body === undefined || init.body === null ? "" : String(init.body);
    calls.push({ method, url, body });
    const handler = routes[`${method} ${url.origin}${url.pathname}`];
    if (!handler) throw new Error(`unexpected fetch: ${method} ${url.href}`);
    return handler(url, init);
  });
  vi.stubGlobal("fetch", mock);
  return { calls };
}

export const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
