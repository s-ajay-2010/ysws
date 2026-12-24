import { createHmac } from "node:crypto";
import { eq } from "drizzle-orm";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { auditEvents, hackatimeAccounts, hackatimeLinks, projects, reviews, type User } from "../src/db/schema.js";
import { call, client, createTestEnv, json, makeUser, resetDb, stubFetch, type TestEnv } from "./helpers.js";

const SPEC = { ship_fields: [{ key: "hardware", label: "Did you build hardware?", type: "checkbox", required: true }] };

let env: TestEnv;
beforeAll(async () => {
  env = await createTestEnv({}, SPEC);
});
afterAll(() => env.pg.close());
beforeEach(async () => {
  await resetDb(env.db);
  vi.unstubAllGlobals();
});

function stubServices(opts: { languages?: Record<string, number> } = {}) {
  const ari: { body: string; signature: string }[] = [];
  const stub = stubFetch({
    "GET https://hackatime.test/api/v1/authenticated/projects": () => json({ projects: [{ name: "thing", total_seconds: 7200 }, { name: "other", total_seconds: 60 }] }),
    "GET https://hackatime.test/api/v1/users/ht-42/stats": () => json({ data: { languages: [{ name: "Python", total_seconds: 7000 }], total_seconds: 7200 } }),
    "GET https://github-api.test/repos/me/thing/languages": () => json(opts.languages ?? { Python: 9000, Shell: 100 }),
    "GET https://github-api.test/repos/me/thing/git/trees/HEAD": () => json({ tree: [{ type: "blob", path: "main.py" }, { type: "tree", path: "src" }] }),
    "POST https://ari.test/api/ingest/prog-1": (_url, init) => {
      ari.push({ body: String(init.body), signature: (init.headers as Record<string, string>)["X-Ari-Signature"]! });
      return json({ id: "ari-sub-1", status: "accepted" });
    },
  });
  return { ...stub, ari };
}

async function linkedOwner(): Promise<User> {
  const user = await makeUser(env.db);
  await env.db.insert(hackatimeAccounts).values({ userId: user.id, hackatimeUserId: "ht-42", accessToken: env.deps.enc.encrypt("ht-access-token") });
  return user;
}

async function readyProject(user: User, attrs: Partial<typeof projects.$inferInsert> = {}) {
  const [project] = await env.db
    .insert(projects)
    .values({ userId: user.id, name: "Thing", repoUrl: "https://github.com/me/thing", demoUrl: "https://thing.example", extra: { hardware: true }, ...attrs })
    .returning();
  await env.db.insert(hackatimeLinks).values({ projectId: project!.id, userId: user.id, name: "thing" });
  return project!;
}

describe("projects", () => {
  it("validates and canonicalises what the owner writes", async () => {
    const browser = await client(env.db, await makeUser(env.db));
    const bad = await call(env, "POST", "/api/v1/projects/", { client: browser, body: { name: "  ", repo_url: "https://gitlab.com/a/b", extra: { nope: 1 } } });
    expect(bad.status).toBe(400);
    const errors = await bad.json();
    expect(Object.keys(errors)).toEqual(expect.arrayContaining(["name", "repo_url"]));

    const ok = await call(env, "POST", "/api/v1/projects/", { client: browser, body: { name: "Thing", repo_url: "http://www.github.com/Me/Thing.git", extra: { hardware: true } } });
    expect(ok.status).toBe(201);
    const project = await ok.json();
    expect(project).toMatchObject({ name: "Thing", repo_url: "https://github.com/Me/Thing", state: "draft", extra: { hardware: true }, hackatime_projects: [] });

    const extra = await call(env, "PATCH", `/api/v1/projects/${project.id}/`, { client: browser, body: { extra: { hardware: "yes" } } });
    expect(extra.status).toBe(400);
    expect((await extra.json()).extra.hardware).toBe("Must be true or false.");

    const list = await (await call(env, "GET", "/api/v1/projects/", { client: browser })).json();
    expect(list.results.map((p: { id: number }) => p.id)).toEqual([project.id]);
  });

  it("hides other people's projects on read and refuses their writes", async () => {
    const owner = await linkedOwner();
    const project = await readyProject(owner);
    const stranger = await client(env.db, await makeUser(env.db));
    expect((await call(env, "GET", `/api/v1/projects/${project.id}/`, { client: stranger })).status).toBe(404);
    expect((await call(env, "PATCH", `/api/v1/projects/${project.id}/`, { client: stranger, body: { name: "x" } })).status).toBe(403);
    expect((await call(env, "POST", `/api/v1/projects/${project.id}/ship/`, { client: stranger })).status).toBe(403);
    const admin = await client(env.db, await makeUser(env.db, { role: "admin" }));
    expect((await call(env, "GET", `/api/v1/projects/${project.id}/`, { client: admin })).status).toBe(200);
  });

  it("links only the owner's own Hackatime projects", async () => {
    stubServices();
    const owner = await linkedOwner();
    const browser = await client(env.db, owner);
    const [project] = await env.db.insert(projects).values({ userId: owner.id, name: "Thing" }).returning();
    const unknown = await call(env, "PUT", `/api/v1/projects/${project!.id}/hackatime/`, { client: browser, body: { names: ["not-mine"] } });
    expect(unknown.status).toBe(400);
    const res = await call(env, "PUT", `/api/v1/projects/${project!.id}/hackatime/`, { client: browser, body: { names: ["thing", "other"] } });
    expect(res.status).toBe(200);
    expect((await res.json()).hackatime_projects).toEqual(["other", "thing"]);

    // The same Hackatime project can't count towards a second project.
    const [second] = await env.db.insert(projects).values({ userId: owner.id, name: "Second" }).returning();
    const twice = await call(env, "PUT", `/api/v1/projects/${second!.id}/hackatime/`, { client: browser, body: { names: ["thing"] } });
    expect(twice.status).toBe(400);
    expect((await twice.json()).detail).toMatch(/already linked/);
  });
});

describe("shipping", () => {
  it("checks, submits a signed body to Ari and locks the project", async () => {
    const stub = stubServices();
    const owner = await linkedOwner();
    const project = await readyProject(owner);
    const browser = await client(env.db, owner);

    const res = await call(env, "POST", `/api/v1/projects/${project.id}/ship/`, { client: browser });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.state).toBe("in_review");
    expect(body.check).toMatchObject({ status: "pass", source: "github" });
    expect(body.review).toMatchObject({ ari_id: "ari-sub-1", status: "pending", version: 1 });

    expect(stub.ari).toHaveLength(1);
    const sent = stub.ari[0]!;
    expect(sent.signature).toBe(createHmac("sha256", "ari-signing").update(sent.body).digest("hex"));
    const payload = JSON.parse(sent.body);
    expect(payload).toMatchObject({ external_id: String(project.id), title: "Thing", hackatime_projects: ["thing"], maker: { program_minutes: 120 } });
    expect(Object.keys(payload)).toEqual([...Object.keys(payload)].sort()); // canonical key order

    const [stored] = await env.db.select().from(projects).where(eq(projects.id, project.id));
    expect(stored).toMatchObject({ state: "in_review", totalSeconds: 7200, checkStatus: "pass" });
    expect((await env.db.select().from(auditEvents)).map((a) => a.action)).toContain("review.submitted");

    const locked = await call(env, "PATCH", `/api/v1/projects/${project.id}/`, { client: browser, body: { name: "Changed" } });
    expect(locked.status).toBe(409);
    expect((await locked.json()).code).toBe("project_locked");
    const again = await call(env, "POST", `/api/v1/projects/${project.id}/ship/`, { client: browser });
    expect((await again.json()).code).toBe("already_in_review");
  });

  it("lists what the reviewers still need, without calling Ari", async () => {
    const stub = stubServices();
    const owner = await linkedOwner();
    const project = await readyProject(owner, { demoUrl: "", extra: {} });
    const res = await call(env, "POST", `/api/v1/projects/${project.id}/ship/`, { client: await client(env.db, owner) });
    expect(res.status).toBe(409);
    const body = await res.json();
    expect(body.code).toBe("incomplete_submission");
    expect(body.fields).toEqual(["demo_url", "extra.hardware"]);
    expect(stub.ari).toHaveLength(0);
    const [stored] = await env.db.select().from(projects).where(eq(projects.id, project.id));
    expect(stored!.state).toBe("draft");
  });

  it("holds a project that fails the program's rules at needs_checkpoint", async () => {
    const strict = await createTestEnv({ LANG_REQUIRED: "Rust", LANG_MIN_RATIO: "0.8" }, SPEC);
    const prev = env;
    env = strict;
    try {
      const stub = stubServices();
      const owner = await linkedOwner();
      const project = await readyProject(owner);
      const res = await call(env, "POST", `/api/v1/projects/${project.id}/ship/`, { client: await client(env.db, owner) });
      const body = await res.json();
      expect(body.state).toBe("needs_checkpoint");
      expect(body.check.status).toBe("fail");
      expect(body.check.reasons[0]).toMatch(/Rust is 0\.0% of the code; 80% is required/);
      expect(body.review).toBeUndefined();
      expect(stub.ari).toHaveLength(0);
      expect(await env.db.select().from(reviews)).toHaveLength(0);
    } finally {
      env = prev;
      await strict.pg.close();
    }
  });

  it("answers 502-ish when Ari is down, leaving the project shippable", async () => {
    stubFetch({
      "GET https://hackatime.test/api/v1/users/ht-42/stats": () => json({ data: { languages: [], total_seconds: 7200 } }),
      "GET https://github-api.test/repos/me/thing/languages": () => json({ Python: 1 }),
      "GET https://github-api.test/repos/me/thing/git/trees/HEAD": () => json({ tree: [] }),
      "POST https://ari.test/api/ingest/prog-1": () => json({ error: "down" }, 500),
    });
    const owner = await linkedOwner();
    const project = await readyProject(owner);
    const res = await call(env, "POST", `/api/v1/projects/${project.id}/ship/`, { client: await client(env.db, owner) });
    expect(res.status).toBe(500);
    expect((await res.json()).code).toBe("review_unavailable");
    const [stored] = await env.db.select().from(projects).where(eq(projects.id, project.id));
    expect(stored!.state).toBe("draft");
    expect(await env.db.select().from(reviews)).toHaveLength(0);
  });
});
