import { createHmac } from "node:crypto";
import { eq, sql } from "drizzle-orm";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { ariDeliveries, auditEvents, ledgerEntries, projects, reviews, type User } from "../src/db/schema.js";
import { recordAudit } from "../src/lib/audit.js";
import { creditShip } from "../src/services/ledger.js";
import { rawRequest, createTestEnv, makeUser, resetDb, type TestEnv } from "./helpers.js";

let env: TestEnv;
beforeAll(async () => {
  env = await createTestEnv({ MAX_HOURS_PER_PROJECT: "50" }, { multipliers: { first_ship: { enabled: true, multiplier: 1.5 } } });
});
afterAll(() => env.pg.close());
beforeEach(() => resetDb(env.db));

let deliveries = 0;
function deliver(payload: unknown, opts: { secret?: string; deliveryId?: string; timestamp?: number; raw?: string } = {}) {
  const raw = opts.raw ?? JSON.stringify(payload);
  const timestamp = String(opts.timestamp ?? Math.floor(Date.now() / 1000));
  const deliveryId = opts.deliveryId ?? `d-${++deliveries}`;
  const signature = createHmac("sha256", opts.secret ?? "ari-webhook").update(`${timestamp}.${deliveryId}.${raw}`).digest("hex");
  return rawRequest(env, "http://localhost/api/v1/webhooks/ari", {
    method: "POST",
    headers: { Host: "localhost", "Content-Type": "application/json", "X-Ari-Timestamp": timestamp, "X-Ari-Delivery-Id": deliveryId, "X-Ari-Signature": signature },
    body: raw,
  });
}

async function inReview(user: User, ariId = "ari-1", totalSeconds = 3 * 3600) {
  const [project] = await env.db.insert(projects).values({ userId: user.id, name: "Thing", state: "in_review", totalSeconds }).returning();
  await env.db.insert(reviews).values({ projectId: project!.id, ariId, status: "pending" });
  return project!;
}

const approved = (projectId: number, id = "ari-1", minutes = 120) => ({ event: "review.approved", external_id: String(projectId), id, review: { approved_minutes: minutes } });

describe("Ari webhook verification", () => {
  it("rejects a bad signature, a wrong secret and a stale timestamp", async () => {
    const user = await makeUser(env.db);
    const project = await inReview(user);
    expect((await deliver(approved(project.id), { secret: "wrong" })).status).toBe(401);
    expect((await deliver(approved(project.id), { timestamp: Math.floor(Date.now() / 1000) - 3600 })).status).toBe(401);
    const tampered = await rawRequest(env, "http://localhost/api/v1/webhooks/ari", {
      method: "POST",
      headers: { Host: "localhost", "X-Ari-Timestamp": String(Math.floor(Date.now() / 1000)), "X-Ari-Delivery-Id": "x", "X-Ari-Signature": "00".repeat(32) },
      body: JSON.stringify(approved(project.id)),
    });
    expect(tampered.status).toBe(401);
    expect(await env.db.select().from(ledgerEntries)).toHaveLength(0);
  });

  it("refuses a payload without event or external_id", async () => {
    expect((await deliver({ event: "review.approved" })).status).toBe(422);
    expect((await deliver(null, { raw: "{not json" })).status).toBe(400);
  });
});

describe("Ari decisions", () => {
  it("approves, credits the ledger once and audits it", async () => {
    const user = await makeUser(env.db);
    const project = await inReview(user);
    const res = await deliver(approved(project.id));
    expect(await res.json()).toEqual({ ok: true, handled: true, duplicate: false });

    const [stored] = await env.db.select().from(projects).where(eq(projects.id, project.id));
    expect(stored!.state).toBe("approved");
    const [review] = await env.db.select().from(reviews).where(eq(reviews.projectId, project.id));
    expect(review).toMatchObject({ status: "approved", approvedSeconds: 7200, lastEvent: "review.approved" });
    const rows = await env.db.select().from(ledgerEntries);
    // 2 h x 10/h x 1.5 first-ship bonus
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ kind: "ship", amount: 30, seconds: 7200, projectId: project.id, idempotencyKey: `ship:${project.id}` });
    expect(rows[0]!.details).toEqual({ base: 20, parts: [{ name: "First ship", multiplier: 1.5 }] });
    const [audit] = await env.db.select().from(auditEvents).where(eq(auditEvents.action, "review.decided"));
    expect(audit!.metadata).toMatchObject({ event: "review.approved", ari_id: "ari-1", amount: 30 });
  });

  it("ignores a replayed delivery id", async () => {
    const user = await makeUser(env.db);
    const project = await inReview(user);
    await deliver(approved(project.id), { deliveryId: "same" });
    const replay = await deliver(approved(project.id), { deliveryId: "same" });
    expect(await replay.json()).toEqual({ ok: true, handled: true, duplicate: true });
    expect(await env.db.select().from(ledgerEntries)).toHaveLength(1);
    expect(await env.db.select().from(ariDeliveries)).toHaveLength(1);
  });

  it("never pays twice for a second approval under a new delivery id", async () => {
    const user = await makeUser(env.db);
    const project = await inReview(user);
    await deliver(approved(project.id));
    const second = await deliver(approved(project.id));
    expect(await second.json()).toMatchObject({ handled: false });
    expect(await env.db.select().from(ledgerEntries)).toHaveLength(1);
  });

  it("ignores a decision that names another (older) submission", async () => {
    const user = await makeUser(env.db);
    const project = await inReview(user, "ari-2");
    const res = await deliver(approved(project.id, "ari-1"));
    expect(await res.json()).toMatchObject({ handled: false });
    const noId = await deliver({ event: "review.approved", external_id: String(project.id), review: { approved_minutes: 60 } });
    expect(await noId.json()).toMatchObject({ handled: false });
    const [stored] = await env.db.select().from(projects).where(eq(projects.id, project.id));
    expect(stored!.state).toBe("in_review");
    expect(await env.db.select().from(ledgerEntries)).toHaveLength(0);
  });

  it("caps approved time at what the project logged", async () => {
    const user = await makeUser(env.db);
    const project = await inReview(user, "ari-1", 1800);
    await deliver(approved(project.id, "ari-1", 600));
    const [row] = await env.db.select().from(ledgerEntries);
    expect(row).toMatchObject({ seconds: 1800, amount: 8 }); // 0.5 h x 10 x 1.5 = 7.5 -> 8
  });

  it("sends a project back on review.changes and rejects on review.rejected", async () => {
    const user = await makeUser(env.db);
    const a = await inReview(user, "ari-a");
    const b = await inReview(user, "ari-b");
    await deliver({ event: "review.changes", external_id: String(a.id), id: "ari-a" });
    await deliver({ event: "review.rejected", external_id: String(b.id), id: "ari-b" });
    const states = Object.fromEntries((await env.db.select().from(projects)).map((p) => [p.id, p.state]));
    expect(states).toEqual({ [a.id]: "needs_checkpoint", [b.id]: "rejected" });
    expect(await env.db.select().from(ledgerEntries)).toHaveLength(0);
  });

  it("doesn't apply a decision to a project that isn't in review", async () => {
    const user = await makeUser(env.db);
    const project = await inReview(user);
    await env.db.update(projects).set({ state: "needs_checkpoint" }).where(eq(projects.id, project.id));
    const res = await deliver(approved(project.id));
    expect(await res.json()).toMatchObject({ handled: false });
    expect(await env.db.select().from(ledgerEntries)).toHaveLength(0);
  });
});

describe("ledger", () => {
  it("credits a ship once per project, whatever the caller", async () => {
    const user = await makeUser(env.db);
    const [project] = await env.db.insert(projects).values({ userId: user.id, name: "P", state: "approved" }).returning();
    const first = await creditShip(env.db, env.deps.config, project!, 3600);
    const second = await creditShip(env.db, env.deps.config, project!, 99 * 3600);
    expect(second!.id).toBe(first!.id);
    expect(await env.db.select().from(ledgerEntries)).toHaveLength(1);
  });

  it("caps hours per project (MAX_HOURS_PER_PROJECT)", async () => {
    const user = await makeUser(env.db);
    const [project] = await env.db.insert(projects).values({ userId: user.id, name: "P", state: "approved" }).returning();
    const entry = await creditShip(env.db, env.deps.config, project!, 80 * 3600);
    expect(entry).toMatchObject({ seconds: 50 * 3600, amount: 750 });
  });

  it("is append-only, even to raw SQL", async () => {
    const user = await makeUser(env.db);
    const [project] = await env.db.insert(projects).values({ userId: user.id, name: "P" }).returning();
    await creditShip(env.db, env.deps.config, project!, 3600);
    await recordAudit(env.db, "test.event", { metadata: { n: 1 } });
    await expect(env.db.execute(sql`UPDATE audit_events SET action = 'x'`)).rejects.toThrow();
    await expect(env.db.execute(sql`UPDATE ledger_entries SET amount = 1000000`)).rejects.toThrow();
    await expect(env.db.execute(sql`DELETE FROM ledger_entries`)).rejects.toThrow();
    await expect(env.db.execute(sql`DELETE FROM audit_events`)).rejects.toThrow();
  });
});
