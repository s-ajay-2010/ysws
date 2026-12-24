import { describe, expect, it } from "vitest";
import { ConfigError, loadConfig } from "../src/config.js";
import { Encryptor } from "../src/lib/crypto.js";
import { evaluate } from "../src/services/checks.js";
import { parseSpec, SpecError } from "../src/spec.js";
import { BASE_ENV, TEST_KEY } from "./helpers.js";

describe("ysws.json", () => {
  it("defaults to Ari reviews, the shop on and the four multiplier blocks", () => {
    const spec = parseSpec({});
    expect(spec.reviews.mode).toBe("ari");
    expect(spec.reviews.stages).toEqual(["fraud", "first_pass", "second_pass"]);
    expect(spec.modules).toEqual({ shop: true, slack: true, airtable: false });
    expect(spec.payout_blocks.map((b) => b.type)).toEqual(["quality", "first_ship", "streak", "events"]);
  });

  it("lists every problem at once", () => {
    try {
      parseSpec({ reviews: { mode: "nope", claim_minutes: 1 }, ship_fields: [{ key: "Bad Key" }], payouts: { blocks: [{ type: "cap" }] }, env: { lower: "x" } });
      throw new Error("expected a SpecError");
    } catch (err) {
      expect(err).toBeInstanceOf(SpecError);
      const errors = (err as SpecError).errors;
      expect(errors).toEqual(
        expect.arrayContaining([
          "reviews.mode: must be 'ari' or 'own'",
          "reviews.claim_minutes: must be at least 5",
          "ship_fields[0].key: lower-case letters, digits and _ (2-31 chars)",
          "payouts.blocks[0].max: must be at least 1",
          "env: 'lower' isn't an environment variable name",
        ]),
      );
    }
  });

  it("takes env defaults from the file, but a real variable wins", () => {
    const spec = parseSpec({ env: { PROGRAM_NAME: "From File", CURRENCY_PER_HOUR: 7, LANG_REQUIRED: ["Rust", "C"] } });
    const config = loadConfig({ ...BASE_ENV, PROGRAM_NAME: "From Env", CURRENCY_PER_HOUR: "" }, spec);
    expect(config.program.name).toBe("From Env");
    expect(config.rules.currencyPerHour).toBe(7);
    expect(config.rules.langRequired).toEqual(["Rust", "C"]);
    expect(config.program.slug).toBe("from-env");
  });

  it("refuses the own-review pipeline, which only the Django backend has", () => {
    const spec = parseSpec({ reviews: { mode: "own" } });
    expect(() => loadConfig(BASE_ENV, spec)).toThrow(ConfigError);
  });

  it("requires a database, an encryption key and, in production, ALLOWED_HOSTS", () => {
    try {
      loadConfig({ NODE_ENV: "production" }, parseSpec({}));
      throw new Error("expected a ConfigError");
    } catch (err) {
      expect((err as ConfigError).errors.map((e) => e.split(":")[0])).toEqual(["DATABASE_URL", "FIELD_ENCRYPTION_KEYS", "ALLOWED_HOSTS"]);
    }
  });
});

describe("encryption at rest", () => {
  it("reads a token Python's cryptography Fernet wrote (Django-compatible keys)", () => {
    const fromPython = "gAAAAABrLVIVYnfNZXOP-7svu6VkFkjk8gU_NdfL5EAjU1rDpgpMleQUKBf-FfiHc6UHJ6kcg0ZLBqKmIH0JFTPq_-5PEQoEEQ==";
    expect(new Encryptor([TEST_KEY]).decrypt(fromPython)).toBe("hello ✓");
  });

  it("rotates: the first key encrypts, every key decrypts, a wrong key fails", () => {
    const oldKey = TEST_KEY;
    const newKey = Buffer.alloc(32, 7).toString("base64url");
    const old = new Encryptor([oldKey]).encrypt("token");
    const ring = new Encryptor([newKey, oldKey]);
    expect(ring.decrypt(old)).toBe("token");
    // New values are written under the new key, which the old ring can't read.
    expect(() => new Encryptor([oldKey]).decrypt(ring.encrypt("again"))).toThrow();
    expect(() => new Encryptor([newKey]).decrypt(old)).toThrow();
  });
});

describe("project check engine", () => {
  const rules = loadConfig({ ...BASE_ENV, LANG_REQUIRED: "Java", LANG_MIN_RATIO: "0.9", LANG_CAPPED: "Kotlin", LANG_CAPPED_MAX_RATIO: "0.02", SOURCE_EXTENSIONS: "java", MIN_SOURCE_FILES: "2", MIN_SHIP_HOURS: "1" }, parseSpec({})).rules;

  it("passes a project that meets every rule (ignored languages left out)", () => {
    const r = evaluate({ languages: { Java: 950, Markdown: 5000, Kotlin: 10 }, filePaths: ["A.java", "B.java"], totalSeconds: 7200 }, rules);
    expect(r.status).toBe("pass");
  });

  it("fails with a reason per broken rule", () => {
    const r = evaluate({ languages: { Java: 50, Kotlin: 50 }, filePaths: ["A.java"], totalSeconds: 600 }, rules);
    expect(r.status).toBe("fail");
    expect(r.reasons).toHaveLength(4);
  });

  it("is inconclusive without language data", () => {
    expect(evaluate({ languages: {}, filePaths: null, totalSeconds: null }, rules).status).toBe("inconclusive");
  });
});
