/**
 * Settings from the environment, with defaults from `ysws.json`.
 *
 * The variable names match the Django backend's `.env.example`, so one `.env`
 * works for either. A real environment variable always wins over the `env`
 * block of `ysws.json`. Every problem is collected and reported at once.
 */
import { loadSpec, type Spec, specEnvDefaults } from "./spec.js";

export class ConfigError extends Error {
  constructor(public readonly errors: string[]) {
    super("environment:\n  - " + errors.join("\n  - "));
  }
}

export interface Program {
  name: string;
  slug: string;
  tagline: string;
  currency_name: string;
  currency_symbol: string;
  track: string;
  contact_email: string;
  slack_channel: string;
}

export interface Config {
  production: boolean;
  debug: boolean;
  port: number;
  databaseUrl: string;
  allowedHosts: string[];
  csrfTrustedOrigins: string[];
  corsAllowedOrigins: string[];
  trustProxy: boolean;
  trustCloudflareIp: boolean;
  sessionCookieSecure: boolean;
  csrfCookieSecure: boolean;
  sessionCookieAge: number;
  logLevel: string;

  hackclub: {
    issuer: string;
    clientId: string;
    clientSecret: string;
    redirectUri: string;
    scopes: string[];
    timeoutMs: number;
    discoveryTtl: number;
    jwksTtl: number;
    clockSkew: number;
    tokenAuthMethod: "client_secret_post" | "client_secret_basic";
    eligibleStatuses: string[];
    stateTtl: number;
    authorizationEndpoint: string;
    tokenEndpoint: string;
    jwksUri: string;
  };
  authPostLoginRedirect: string;
  allowSignups: boolean;
  requireVerification: boolean;

  hackatime: { apiBase: string; clientId: string; clientSecret: string; redirectUri: string; startDate: string | null; timeoutMs: number };
  github: { apiBase: string; token: string; timeoutMs: number };
  encryptionKeys: string[];

  enableShop: boolean;
  program: Program;
  rules: {
    langRequired: string[];
    langMinRatio: number;
    langCapped: string[];
    langCappedMaxRatio: number;
    sourceExtensions: string[];
    minSourceFiles: number;
    minShipHours: number;
    ignoreLangs: string[];
    currencyPerHour: number;
    maxHoursPerProject: number | null;
  };

  ari: { apiBase: string; programId: string; signingSecret: string; webhookSecret: string; timeoutMs: number; webhookTolerance: number };
  cachetBaseUrl: string;
  spec: Spec;
}

const DEFAULT_IGNORE_LANGS = ["Dockerfile", "Shell", "Makefile", "Batchfile", "Markdown", "Text", "JSON", "YAML"];

class Reader {
  errors: string[] = [];
  constructor(private readonly env: Record<string, string | undefined>) {}

  raw(name: string): string | undefined {
    const value = this.env[name];
    return value === undefined || value.trim() === "" ? undefined : value.trim();
  }
  str(name: string, dflt = ""): string {
    return this.raw(name) ?? dflt;
  }
  list(name: string, dflt: string[] = []): string[] {
    const value = this.raw(name);
    if (value === undefined) return dflt;
    return value.split(",").map((s) => s.trim()).filter(Boolean);
  }
  bool(name: string, dflt: boolean): boolean {
    const value = this.raw(name);
    if (value === undefined) return dflt;
    const v = value.toLowerCase();
    if (["1", "true", "yes", "on"].includes(v)) return true;
    if (["0", "false", "no", "off"].includes(v)) return false;
    this.errors.push(`${name}: must be true or false`);
    return dflt;
  }
  num(name: string, dflt: number, opts: { min?: number; max?: number; integer?: boolean } = {}): number {
    const value = this.raw(name);
    if (value === undefined) return dflt;
    const n = Number(value);
    if (!Number.isFinite(n) || (opts.integer && !Number.isInteger(n))) {
      this.errors.push(`${name}: must be ${opts.integer ? "a whole number" : "a number"}`);
      return dflt;
    }
    if (opts.min !== undefined && n < opts.min) this.errors.push(`${name}: must be at least ${opts.min}`);
    if (opts.max !== undefined && n > opts.max) this.errors.push(`${name}: must be at most ${opts.max}`);
    return n;
  }
  optionalInt(name: string, min: number): number | null {
    return this.raw(name) === undefined ? null : this.num(name, 0, { min, integer: true });
  }
}

const slugify = (name: string): string =>
  name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 50) || "ysws";

function extensions(values: string[]): string[] {
  return values.map((v) => v.trim().toLowerCase()).filter(Boolean).map((v) => (v.startsWith(".") ? v : `.${v}`));
}

/**
 * Build the settings. `env` defaults to `process.env`; `spec` to the parsed
 * `ysws.json` (tests pass both).
 */
export function loadConfig(env: Record<string, string | undefined> = process.env, spec: Spec = loadSpec(process.env)): Config {
  const merged: Record<string, string | undefined> = { ...specEnvDefaults(spec), ...Object.fromEntries(Object.entries(env).filter(([, v]) => v !== undefined && v !== "")) };
  const r = new Reader(merged);
  const production = r.str("NODE_ENV") === "production";
  const debug = r.bool("DEBUG", !production);

  const name = r.str("PROGRAM_NAME", "YSWS");
  const slug = r.str("PROGRAM_SLUG") || slugify(name);
  if (!/^[a-z0-9-]+$/.test(slug)) r.errors.push("PROGRAM_SLUG: lower-case letters, digits and dashes");

  const startDate = r.raw("HACKATIME_START_DATE") ?? null;
  if (startDate !== null && (!/^\d{4}-\d{2}-\d{2}$/.test(startDate) || Number.isNaN(Date.parse(startDate)))) {
    r.errors.push("HACKATIME_START_DATE: must be a date like 2026-07-01");
  }

  const tokenAuthMethod = r.str("HACKCLUB_TOKEN_AUTH_METHOD", "client_secret_post");
  if (tokenAuthMethod !== "client_secret_post" && tokenAuthMethod !== "client_secret_basic") {
    r.errors.push("HACKCLUB_TOKEN_AUTH_METHOD: client_secret_post or client_secret_basic");
  }

  const config: Config = {
    production,
    debug,
    port: r.num("PORT", 8000, { min: 1, max: 65535, integer: true }),
    databaseUrl: r.str("DATABASE_URL"),
    // DJANGO_* names are read too, so a Django .env works unchanged.
    allowedHosts: r.list("ALLOWED_HOSTS", r.list("DJANGO_ALLOWED_HOSTS")),
    csrfTrustedOrigins: r.list("CSRF_TRUSTED_ORIGINS", r.list("DJANGO_CSRF_TRUSTED_ORIGINS")),
    corsAllowedOrigins: r.list("CORS_ALLOWED_ORIGINS"),
    trustProxy: r.bool("TRUST_PROXY", false),
    trustCloudflareIp: r.bool("TRUST_CLOUDFLARE_IP", false),
    sessionCookieSecure: r.bool("SESSION_COOKIE_SECURE", production),
    csrfCookieSecure: r.bool("CSRF_COOKIE_SECURE", production),
    sessionCookieAge: r.num("SESSION_COOKIE_AGE", 14 * 24 * 3600, { min: 300, integer: true }),
    logLevel: r.str("LOG_LEVEL", "INFO"),

    hackclub: {
      issuer: r.str("HACKCLUB_ISSUER", "https://auth.hackclub.com").replace(/\/+$/, ""),
      clientId: r.str("HACKCLUB_CLIENT_ID"),
      clientSecret: r.str("HACKCLUB_CLIENT_SECRET"),
      redirectUri: r.str("HACKCLUB_REDIRECT_URI", "http://localhost:8000/api/v1/auth/callback"),
      scopes: r.list("HACKCLUB_SCOPES", ["openid", "profile", "email", "name", "slack_id", "verification_status", "address"]),
      timeoutMs: r.num("HACKCLUB_TIMEOUT_SECONDS", 8, { min: 1 }) * 1000,
      discoveryTtl: r.num("HACKCLUB_DISCOVERY_TTL_SECONDS", 3600, { min: 0, integer: true }),
      jwksTtl: r.num("HACKCLUB_JWKS_TTL_SECONDS", 300, { min: 0, integer: true }),
      clockSkew: r.num("HACKCLUB_CLOCK_SKEW_SECONDS", 60, { min: 0, max: 600, integer: true }),
      tokenAuthMethod: tokenAuthMethod as Config["hackclub"]["tokenAuthMethod"],
      eligibleStatuses: r.list("HACKCLUB_ELIGIBLE_STATUSES", ["verified"]),
      stateTtl: r.num("AUTH_STATE_TTL_SECONDS", 600, { min: 60, integer: true }),
      authorizationEndpoint: r.str("HACKCLUB_AUTHORIZATION_ENDPOINT"),
      tokenEndpoint: r.str("HACKCLUB_TOKEN_ENDPOINT"),
      jwksUri: r.str("HACKCLUB_JWKS_URI"),
    },
    authPostLoginRedirect: r.str("AUTH_POST_LOGIN_REDIRECT", "/app/"),
    allowSignups: r.bool("ALLOW_SIGNUPS", true),
    requireVerification: r.bool("REQUIRE_VERIFICATION", false),

    hackatime: {
      apiBase: r.str("HACKATIME_API_BASE", "https://hackatime.hackclub.com").replace(/\/+$/, ""),
      clientId: r.str("HACKATIME_CLIENT_ID"),
      clientSecret: r.str("HACKATIME_CLIENT_SECRET"),
      redirectUri: r.str("HACKATIME_REDIRECT_URI", "http://localhost:8000/api/v1/hackatime/callback"),
      startDate,
      timeoutMs: r.num("HACKATIME_TIMEOUT_SECONDS", 8, { min: 1 }) * 1000,
    },
    github: {
      apiBase: r.str("GITHUB_API_BASE", "https://api.github.com").replace(/\/+$/, ""),
      token: r.str("GITHUB_TOKEN"),
      timeoutMs: r.num("GITHUB_TIMEOUT_SECONDS", 8, { min: 1 }) * 1000,
    },
    encryptionKeys: r.list("FIELD_ENCRYPTION_KEYS"),

    enableShop: r.bool("ENABLE_SHOP", true),
    program: {
      name,
      slug,
      tagline: r.str("PROGRAM_TAGLINE", "You Ship, We Ship."),
      currency_name: r.str("CURRENCY_NAME", "Tokens"),
      currency_symbol: r.str("CURRENCY_SYMBOL", "TK"),
      track: r.str("PROGRAM_TRACK", "software"),
      contact_email: r.str("PROGRAM_CONTACT_EMAIL"),
      slack_channel: r.str("PROGRAM_SLACK_CHANNEL"),
    },
    rules: {
      langRequired: r.list("LANG_REQUIRED"),
      langMinRatio: r.num("LANG_MIN_RATIO", 0, { min: 0, max: 1 }),
      langCapped: r.list("LANG_CAPPED"),
      langCappedMaxRatio: r.num("LANG_CAPPED_MAX_RATIO", 1, { min: 0, max: 1 }),
      sourceExtensions: extensions(r.list("SOURCE_EXTENSIONS")),
      minSourceFiles: r.num("MIN_SOURCE_FILES", 0, { min: 0, integer: true }),
      minShipHours: r.num("MIN_SHIP_HOURS", 0, { min: 0 }),
      ignoreLangs: r.list("IGNORE_LANGS", DEFAULT_IGNORE_LANGS),
      currencyPerHour: r.num("CURRENCY_PER_HOUR", 5, { min: 1, integer: true }),
      maxHoursPerProject: r.optionalInt("MAX_HOURS_PER_PROJECT", 1),
    },

    ari: {
      apiBase: r.str("ARI_API_BASE", "https://webhooks.ari.hackclub.com").replace(/\/+$/, ""),
      programId: r.str("ARI_PROGRAM_ID"),
      signingSecret: r.str("ARI_SIGNING_SECRET"),
      webhookSecret: r.str("ARI_WEBHOOK_SECRET"),
      timeoutMs: r.num("ARI_TIMEOUT_SECONDS", 15, { min: 1 }) * 1000,
      webhookTolerance: r.num("ARI_WEBHOOK_TOLERANCE_SECONDS", 300, { min: 30, integer: true }),
    },
    cachetBaseUrl: r.str("CACHET_BASE_URL", "https://cachet.dunkirk.sh").replace(/\/+$/, ""),
    spec,
  };

  if (!config.databaseUrl) r.errors.push("DATABASE_URL: required");
  if (!config.encryptionKeys.length) r.errors.push("FIELD_ENCRYPTION_KEYS: required (see .env.example to generate one)");
  for (const key of config.encryptionKeys) {
    if (Buffer.from(key, "base64url").length !== 32) r.errors.push("FIELD_ENCRYPTION_KEYS: each key must be urlsafe base64 of 32 bytes");
  }
  if (production && !config.allowedHosts.length) r.errors.push("ALLOWED_HOSTS: required in production");
  const pinned = [config.hackclub.authorizationEndpoint, config.hackclub.tokenEndpoint, config.hackclub.jwksUri].filter(Boolean).length;
  if (pinned && pinned !== 3) {
    r.errors.push("HACKCLUB_AUTHORIZATION_ENDPOINT, HACKCLUB_TOKEN_ENDPOINT and HACKCLUB_JWKS_URI must be set together");
  }
  if (spec.reviews.mode === "own") {
    // The built-in review pipeline (claims, stages, reviewer panel) lives in the
    // Django backend only; failing here beats silently never reviewing ships.
    r.errors.push("ysws.json reviews.mode 'own' is not supported by the TypeScript backend; use 'ari' or the Django backend");
  }

  if (r.errors.length) throw new ConfigError(r.errors);
  return config;
}

/** The shop is open when both the program and the environment allow it. */
export const shopIsOpen = (config: Config): boolean => config.enableShop && config.spec.modules.shop;
