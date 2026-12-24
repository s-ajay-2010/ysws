import { createHash } from "node:crypto";
import { eq } from "drizzle-orm";
import { exportJWK, generateKeyPair, SignJWT } from "jose";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { auditEvents, sessions, users } from "../src/db/schema.js";
import { sha256 } from "../src/lib/crypto.js";
import { call, client, createTestEnv, json, makeUser, resetDb, setCookies, stubFetch, type TestEnv } from "./helpers.js";

let env: TestEnv;
let privateKey: CryptoKey;
let jwk: Record<string, unknown>;

beforeAll(async () => {
  env = await createTestEnv();
  const pair = await generateKeyPair("RS256", { extractable: true });
  privateKey = pair.privateKey;
  jwk = { ...(await exportJWK(pair.publicKey)), kid: "k1", alg: "RS256", use: "sig" };
});
afterAll(() => env.pg.close());
beforeEach(async () => {
  await resetDb(env.db);
  vi.unstubAllGlobals();
});

interface Provider { tokenRequests: URLSearchParams[] }

/** Hack Club Auth: discovery, keys, and a token endpoint signing `claims(nonce)`. */
function stubProvider(claims: (nonce: string) => Record<string, unknown>, nonceRef: { value: string }): Provider {
  const tokenRequests: URLSearchParams[] = [];
  stubFetch({
    "GET https://auth.test/.well-known/openid-configuration": () =>
      json({ authorization_endpoint: "https://auth.test/oauth/authorize", token_endpoint: "https://auth.test/oauth/token", jwks_uri: "https://auth.test/jwks" }),
    "GET https://auth.test/jwks": () => json({ keys: [jwk] }),
    "POST https://auth.test/oauth/token": async (_url, init) => {
      tokenRequests.push(new URLSearchParams(String(init.body)));
      const idToken = await new SignJWT(claims(nonceRef.value))
        .setProtectedHeader({ alg: "RS256", kid: "k1" })
        .setIssuedAt()
        .setExpirationTime("5m")
        .sign(privateKey);
      return json({ id_token: idToken, access_token: "x" });
    },
  });
  return { tokenRequests };
}

const goodClaims = (nonce: string) => ({
  iss: "https://auth.test",
  aud: "client-123",
  sub: "hca-sub-1",
  nonce,
  email: "Maker@Example.com",
  name: "Maker",
  slack_id: "U0MAKER",
  verification_status: "verified",
});

async function startLogin(next = "/app/") {
  const res = await call(env, "GET", `/api/v1/auth/login?next=${encodeURIComponent(next)}`);
  expect(res.status).toBe(302);
  const location = new URL(res.headers.get("location")!);
  return { location, sessionCookie: setCookies(res).sessionid! };
}

describe("Hack Club Auth sign-in", () => {
  it("signs in with PKCE, verifies the ID token, rotates the session and audits it", async () => {
    const nonce = { value: "" };
    const provider = stubProvider(goodClaims, nonce);
    const { location, sessionCookie } = await startLogin("/app/#/shop");
    expect(location.origin + location.pathname).toBe("https://auth.test/oauth/authorize");
    expect(location.searchParams.get("code_challenge_method")).toBe("S256");
    expect(location.searchParams.get("client_id")).toBe("client-123");
    nonce.value = location.searchParams.get("nonce")!;

    const res = await call(env, "GET", `/api/v1/auth/callback?code=abc&state=${location.searchParams.get("state")}`, {
      headers: { Cookie: `sessionid=${sessionCookie}` },
    });
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/app/#/shop");

    // PKCE: the verifier sent to the token endpoint hashes to the challenge.
    const verifier = provider.tokenRequests[0]!.get("code_verifier")!;
    expect(createHash("sha256").update(verifier).digest("base64url")).toBe(location.searchParams.get("code_challenge"));

    // A brand-new session token; the pre-login one is gone.
    const cookies = setCookies(res);
    expect(cookies.sessionid).toBeTruthy();
    expect(cookies.sessionid).not.toBe(sessionCookie);
    expect(cookies.csrftoken).toBeTruthy();
    expect(await env.db.select().from(sessions).where(eq(sessions.id, sha256(sessionCookie)))).toHaveLength(0);

    const session = await (await call(env, "GET", "/api/v1/session", { headers: { Cookie: `sessionid=${cookies.sessionid}` } })).json();
    expect(session.user.email).toBe("maker@example.com");
    expect(session.user.is_eligible).toBe(true);
    expect(session.user.balance).toBe(0);
    expect(session.csrf_token).toMatch(/^[A-Za-z0-9_-]{43}$/);

    const actions = (await env.db.select().from(auditEvents)).map((a) => a.action);
    expect(actions).toEqual(expect.arrayContaining(["account.created", "auth.login_succeeded"]));
  });

  it("refuses a callback whose state doesn't match the session", async () => {
    stubProvider(goodClaims, { value: "" });
    const { sessionCookie } = await startLogin();
    const res = await call(env, "GET", "/api/v1/auth/callback?code=abc&state=forged", { headers: { Cookie: `sessionid=${sessionCookie}` } });
    expect(res.status).toBe(400);
    expect((await res.json()).code).toBe("invalid_state");
    expect(await env.db.select().from(users)).toHaveLength(0);
  });

  it("refuses an ID token whose nonce belongs to another sign-in", async () => {
    stubProvider(goodClaims, { value: "someone-elses-nonce" });
    const { location, sessionCookie } = await startLogin();
    const res = await call(env, "GET", `/api/v1/auth/callback?code=abc&state=${location.searchParams.get("state")}`, { headers: { Cookie: `sessionid=${sessionCookie}` } });
    expect(res.status).toBe(400);
    expect((await res.json()).code).toBe("nonce_mismatch");
  });

  it("refuses an ID token issued for another app", async () => {
    const nonce = { value: "" };
    stubProvider((n) => ({ ...goodClaims(n), aud: "other-app" }), nonce);
    const { location, sessionCookie } = await startLogin();
    nonce.value = location.searchParams.get("nonce")!;
    const res = await call(env, "GET", `/api/v1/auth/callback?code=abc&state=${location.searchParams.get("state")}`, { headers: { Cookie: `sessionid=${sessionCookie}` } });
    expect((await res.json()).code).toBe("audience_mismatch");
  });

  it("ignores an off-site next", async () => {
    stubProvider(goodClaims, { value: "" });
    const res = await call(env, "GET", `/api/v1/auth/login?next=${encodeURIComponent("//evil.example/x")}`);
    const cookie = setCookies(res).sessionid!;
    const [row] = await env.db.select().from(sessions).where(eq(sessions.id, sha256(cookie)));
    expect(row!.data["auth.next"]).toBe("/app/");
  });

  it("keeps a banned account out", async () => {
    const nonce = { value: "" };
    stubProvider(goodClaims, nonce);
    await makeUser(env.db, { hcaId: "hca-sub-1", isBanned: true });
    const { location, sessionCookie } = await startLogin();
    nonce.value = location.searchParams.get("nonce")!;
    const res = await call(env, "GET", `/api/v1/auth/callback?code=abc&state=${location.searchParams.get("state")}`, { headers: { Cookie: `sessionid=${sessionCookie}` } });
    expect(res.status).toBe(403);
    expect((await res.json()).code).toBe("account_banned");
  });

  it("rate limits sign-in attempts", async () => {
    stubProvider(goodClaims, { value: "" });
    for (let i = 0; i < 20; i++) expect((await call(env, "GET", "/api/v1/auth/login")).status).toBe(302);
    const res = await call(env, "GET", "/api/v1/auth/login");
    expect(res.status).toBe(429);
    expect(Number(res.headers.get("retry-after"))).toBeGreaterThan(0);
  });

  it("signs out (with CSRF), deleting the session and auditing it", async () => {
    const user = await makeUser(env.db);
    const browser = await client(env.db, user);
    expect((await call(env, "POST", "/api/v1/auth/logout", { client: browser, csrf: false })).status).toBe(403);
    const res = await call(env, "POST", "/api/v1/auth/logout", { client: browser });
    expect(res.status).toBe(204);
    expect(await env.db.select().from(sessions)).toHaveLength(0);
    const session = await (await call(env, "GET", "/api/v1/session", { client: browser })).json();
    expect(session.user).toBeNull();
    expect((await env.db.select().from(auditEvents)).map((a) => a.action)).toContain("auth.logout");
  });
});

describe("session and admin role check", () => {
  it("reports no user to anonymous callers and issues a CSRF cookie", async () => {
    const res = await call(env, "GET", "/api/v1/session");
    const body = await res.json();
    expect(body.user).toBeNull();
    expect(body.program.name).toBe("Test Ship");
    expect(body.rules.currency_per_hour).toBe(10);
    expect(setCookies(res).csrftoken).toBe(body.csrf_token);
    expect(res.headers.getSetCookie().find((c) => c.startsWith("csrftoken="))).toMatch(/HttpOnly/i);
  });

  it("lets only admins change roles, never their own, and audits it", async () => {
    const admin = await makeUser(env.db, { role: "admin" });
    const member = await makeUser(env.db);
    const asMember = await client(env.db, member);
    const asAdmin = await client(env.db, admin);

    expect((await call(env, "POST", `/api/v1/users/${admin.id}/role`, { client: asMember, body: { role: "user" } })).status).toBe(403);
    expect((await call(env, "GET", "/api/v1/users", { client: asMember })).status).toBe(403);

    const self = await call(env, "POST", `/api/v1/users/${admin.id}/role`, { client: asAdmin, body: { role: "user" } });
    expect(self.status).toBe(409);
    expect((await self.json()).code).toBe("cannot_change_own_role");

    const res = await call(env, "POST", `/api/v1/users/${member.id}/role`, { client: asAdmin, body: { role: "admin", reason: "co-organizer" } });
    expect(res.status).toBe(200);
    expect((await res.json()).role).toBe("admin");
    const [row] = await env.db.select().from(auditEvents).where(eq(auditEvents.action, "account.role_changed"));
    expect(row).toMatchObject({ actorId: admin.id, targetId: String(member.id), metadata: { from: "user", to: "admin", reason: "co-organizer" } });

    const list = await (await call(env, "GET", "/api/v1/users", { client: asAdmin })).json();
    expect(list.results).toHaveLength(2);
  });

  it("drops a banned user's sessions at once", async () => {
    const admin = await makeUser(env.db, { role: "admin" });
    const member = await makeUser(env.db);
    const asMember = await client(env.db, member);
    const res = await call(env, "POST", `/api/v1/users/${member.id}/ban`, { client: await client(env.db, admin), body: { reason: "fraud" } });
    expect(res.status).toBe(200);
    expect((await (await call(env, "GET", "/api/v1/session", { client: asMember })).json()).user).toBeNull();
    expect((await call(env, "GET", "/api/v1/projects/", { client: asMember })).status).toBe(403);
  });

  it("refuses writes to read-only account fields", async () => {
    const member = await makeUser(env.db);
    const res = await call(env, "PATCH", "/api/v1/me", { client: await client(env.db, member), body: { role: "admin" } });
    expect(res.status).toBe(400);
    const [fresh] = await env.db.select().from(users).where(eq(users.id, member.id));
    expect(fresh!.role).toBe("user");
  });
});
