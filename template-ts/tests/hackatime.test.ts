import { createHash } from "node:crypto";
import { eq } from "drizzle-orm";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { auditEvents, hackatimeAccounts, sessions, type User } from "../src/db/schema.js";
import { Encryptor, sha256 } from "../src/lib/crypto.js";
import { call, client, createTestEnv, json, makeUser, resetDb, setCookies, stubFetch, TEST_KEY, type TestEnv } from "./helpers.js";

let env: TestEnv;
beforeAll(async () => {
  env = await createTestEnv();
});
afterAll(() => env.pg.close());
beforeEach(async () => {
  await resetDb(env.db);
  vi.unstubAllGlobals();
});

function stubHackatime(profileId: number) {
  const tokenForms: URLSearchParams[] = [];
  stubFetch({
    "POST https://hackatime.test/oauth/token": (_u, init) => {
      tokenForms.push(new URLSearchParams(String(init.body)));
      return json({ access_token: `secret-token-${profileId}`, scope: "profile read" });
    },
    "GET https://hackatime.test/api/v1/authenticated/me": () => json({ id: profileId, github_username: "maker", trust_factor: { trust_level: "green" } }),
  });
  return { tokenForms };
}

/** Run connect + callback for `user`; returns the callback response. */
async function link(user: User) {
  const browser = await client(env.db, user);
  const start = await call(env, "GET", "/api/v1/hackatime/connect?next=/app/", { client: browser });
  expect(start.status).toBe(302);
  const location = new URL(start.headers.get("location")!);
  const res = await call(env, "GET", `/api/v1/hackatime/callback?code=c0de&state=${location.searchParams.get("state")}`, { client: browser });
  return { res, location, browser };
}

describe("Hackatime link", () => {
  it("needs a signed-in user", async () => {
    expect((await call(env, "GET", "/api/v1/hackatime/connect")).status).toBe(401);
  });

  it("links with PKCE and stores the token encrypted", async () => {
    const { tokenForms } = stubHackatime(42);
    const user = await makeUser(env.db);
    const { res, location, browser } = await link(user);
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/app/");
    expect(location.searchParams.get("code_challenge")).toBe(createHash("sha256").update(tokenForms[0]!.get("code_verifier")!).digest("base64url"));

    const [account] = await env.db.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, user.id));
    expect(account).toMatchObject({ hackatimeUserId: "42", githubUsername: "maker", trustLevel: "green", scopes: "profile read" });
    expect(account!.accessToken).not.toContain("secret-token");
    expect(new Encryptor([TEST_KEY]).decrypt(account!.accessToken)).toBe("secret-token-42");

    const session = await (await call(env, "GET", "/api/v1/session", { client: browser })).json();
    expect(session.user.hackatime_connected).toBe(true);
    expect(session.messages).toEqual([{ level: "success", text: "Hackatime is connected." }]);
    const [audit] = await env.db.select().from(auditEvents).where(eq(auditEvents.action, "hackatime.connected"));
    expect(JSON.stringify(audit!.metadata)).not.toContain("secret-token");
  });

  it("lets one Hackatime identity back only one account", async () => {
    stubHackatime(42);
    const first = await makeUser(env.db);
    await link(first);
    const second = await makeUser(env.db);
    const { res, browser } = await link(second);
    expect(res.headers.get("location")).toBe("/app/");
    const session = await (await call(env, "GET", "/api/v1/session", { client: browser })).json();
    expect(session.messages[0].text).toMatch(/already connected to another account/);
    expect(session.user.hackatime_connected).toBe(false);
    expect(await env.db.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, second.id))).toHaveLength(0);
  });

  it("keeps the identity claimed after a disconnect, and refuses swapping identities", async () => {
    stubHackatime(42);
    const user = await makeUser(env.db);
    const { browser } = await link(user);
    expect((await call(env, "POST", "/api/v1/hackatime/disconnect", { client: browser })).status).toBe(204);
    const [account] = await env.db.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, user.id));
    expect(account).toMatchObject({ accessToken: "", hackatimeUserId: "42" });

    const other = await makeUser(env.db);
    await link(other);
    expect(await env.db.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, other.id))).toHaveLength(0);

    vi.unstubAllGlobals();
    stubHackatime(99);
    await link(user); // a different Hackatime account for the same user
    const [after] = await env.db.select().from(hackatimeAccounts).where(eq(hackatimeAccounts.userId, user.id));
    expect(after!.hackatimeUserId).toBe("42");
  });

  it("refuses a callback for another link attempt", async () => {
    stubHackatime(42);
    const user = await makeUser(env.db);
    const browser = await client(env.db, user);
    await call(env, "GET", "/api/v1/hackatime/connect", { client: browser });
    const res = await call(env, "GET", "/api/v1/hackatime/callback?code=x&state=forged", { client: browser });
    expect(res.status).toBe(400);
    expect((await res.json()).code).toBe("state_mismatch");
  });

  it("keeps the pre-sign-in session token out of the store", async () => {
    const user = await makeUser(env.db);
    const browser = await client(env.db, user);
    const token = /sessionid=([^;]+)/.exec(browser.cookie)![1]!;
    const rows = await env.db.select().from(sessions);
    expect(rows.map((r) => r.id)).toEqual([sha256(token)]);
    const res = await call(env, "GET", "/api/v1/hackatime/connect", { client: browser });
    expect(setCookies(res).sessionid).toBe(token);
  });
});
