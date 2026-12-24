import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { rawRequest, call, client, createTestEnv, makeUser, resetDb, type TestEnv } from "./helpers.js";

let env: TestEnv;
beforeAll(async () => {
  env = await createTestEnv({ CSRF_TRUSTED_ORIGINS: "https://frontend.example" });
});
afterAll(() => env.pg.close());
beforeEach(() => resetDb(env.db));

const project = { name: "Thing" };

describe("CSRF on unsafe methods", () => {
  it("refuses a write without the token", async () => {
    const browser = await client(env.db, await makeUser(env.db));
    const res = await call(env, "POST", "/api/v1/projects/", { client: browser, body: project, csrf: false });
    expect(res.status).toBe(403);
    expect((await res.json()).code).toBe("csrf_failed");
  });

  it("refuses a token that doesn't match the cookie", async () => {
    const browser = await client(env.db, await makeUser(env.db));
    const res = await call(env, "POST", "/api/v1/projects/", { client: browser, body: project, csrf: false, headers: { "X-CSRFToken": "x".repeat(43) } });
    expect(res.status).toBe(403);
  });

  it("refuses a matching token sent from a foreign origin", async () => {
    const browser = await client(env.db, await makeUser(env.db));
    const res = await call(env, "POST", "/api/v1/projects/", { client: browser, body: project, headers: { Origin: "https://evil.example" } });
    expect(res.status).toBe(403);
    expect((await res.json()).detail).toMatch(/Origin/);
  });

  it("accepts the token from our own or a trusted origin", async () => {
    const browser = await client(env.db, await makeUser(env.db));
    expect((await call(env, "POST", "/api/v1/projects/", { client: browser, body: project, headers: { Origin: "http://localhost" } })).status).toBe(201);
    expect((await call(env, "POST", "/api/v1/projects/", { client: browser, body: project, headers: { Origin: "https://frontend.example" } })).status).toBe(201);
  });

  it("needs a Referer over HTTPS when there is no Origin", async () => {
    const browser = await client(env.db, await makeUser(env.db));
    const res = await rawRequest(env, "https://localhost/api/v1/projects/", {
      method: "POST",
      headers: { Host: "localhost", Cookie: browser.cookie, "X-CSRFToken": browser.csrf, "Content-Type": "application/json" },
      body: JSON.stringify(project),
    });
    expect(res.status).toBe(403);
    expect((await res.json()).detail).toMatch(/Referer/);
  });

  it("works with the token GET /session hands out", async () => {
    const user = await makeUser(env.db);
    const browser = await client(env.db, user);
    const cookie = browser.cookie.replace(/csrftoken=[^;]+; /, "");
    const res = await call(env, "GET", "/api/v1/session", { headers: { Cookie: cookie } });
    const token = (await res.json()).csrf_token as string;
    const posted = await call(env, "POST", "/api/v1/projects/", {
      body: project,
      headers: { Cookie: `${cookie}; csrftoken=${token}`, "X-CSRFToken": token },
    });
    expect(posted.status).toBe(201);
  });

  it("leaves the HMAC-signed Ari webhook out of CSRF", async () => {
    const res = await call(env, "POST", "/api/v1/webhooks/ari", { body: { event: "review.approved", external_id: "1" } });
    expect(res.status).toBe(401); // reached the signature check, not a CSRF 403
  });

  it("refuses a Host outside ALLOWED_HOSTS", async () => {
    const strict = await createTestEnv({ ALLOWED_HOSTS: "ysws.example" });
    const res = await call(strict, "GET", "/api/v1/session");
    expect(res.status).toBe(400);
    await strict.pg.close();
  });
});
