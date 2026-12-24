/**
 * The HTTP app. Middleware order matters:
 * request info and ALLOWED_HOSTS -> security headers -> CORS -> body limit ->
 * session + user -> CSRF -> default rate limit -> routes.
 */
import { randomUUID } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { serveStatic } from "@hono/node-server/serve-static";
import { type Context, Hono } from "hono";
import { bodyLimit } from "hono/body-limit";
import { cors } from "hono/cors";
import { secureHeaders } from "hono/secure-headers";
import type { AppEnv, Deps } from "./context.js";
import { ApiError, ValidationError } from "./lib/errors.js";
import { rateLimit } from "./lib/ratelimit.js";
import { hostAllowed, requestInfo } from "./lib/request.js";
import { csrfMiddleware, sessionMiddleware } from "./lib/session.js";
import { authRoutes } from "./routes/auth.js";
import { hackatimeRoutes } from "./routes/hackatime.js";
import { ledgerRoutes } from "./routes/ledger.js";
import { projectRoutes } from "./routes/projects.js";
import { sessionRoutes } from "./routes/session.js";
import { shopRoutes } from "./routes/shop.js";
import { userRoutes } from "./routes/users.js";
import { webhookRoutes } from "./routes/webhooks.js";

const isWebhook = (p: string) => p.startsWith("/api/v1/webhooks/");

export function createApp(deps: Deps, opts: { siteDir?: string } = {}) {
  const app = new Hono<AppEnv>({ strict: false });
  const siteDir = opts.siteDir ?? process.env.SITE_DIR ?? path.resolve(process.cwd(), "site");

  app.use("*", async (c, next) => {
    c.set("deps", deps);
    const requestId = (c.req.header("x-request-id") ?? "").replace(/[^A-Za-z0-9._-]/g, "").slice(0, 64) || randomUUID();
    const req = requestInfo(c, deps.config, requestId);
    c.set("req", req);
    if (!hostAllowed(req.host, deps.config.allowedHosts)) return c.text("Bad Request (invalid host)", 400);
    await next();
    c.header("X-Request-Id", requestId);
  });
  app.use(
    "*",
    secureHeaders({
      contentSecurityPolicy: {
        defaultSrc: ["'self'"],
        scriptSrc: ["'self'"],
        styleSrc: ["'self'", "'unsafe-inline'"],
        imgSrc: ["'self'", "https:", "data:"],
        connectSrc: ["'self'"],
        frameAncestors: ["'none'"],
        formAction: ["'self'"],
        baseUri: ["'self'"],
        objectSrc: ["'none'"],
      },
      strictTransportSecurity: deps.config.sessionCookieSecure ? "max-age=31536000; includeSubDomains" : false,
    }),
  );
  if (deps.config.corsAllowedOrigins.length) {
    app.use("/api/*", cors({ origin: deps.config.corsAllowedOrigins, credentials: true, allowHeaders: ["Content-Type", "X-CSRFToken", "Idempotency-Key"], maxAge: 600 }));
  }

  app.onError((err, c) => {
    if (err instanceof ApiError) return c.json(err.body(), err.status);
    if (err instanceof ValidationError) return c.json(err.fields, 400);
    console.error(`[${c.get("req")?.requestId ?? "-"}] unhandled error`, err);
    return c.json({ detail: "Something went wrong on our side.", code: "server_error" }, 500);
  });
  app.notFound((c) => c.json({ detail: "Not found.", code: "not_found" }, 404));

  app.get("/healthz", (c) => c.text("ok"));

  const api = new Hono<AppEnv>({ strict: false });
  api.use("*", bodyLimit({ maxSize: 1024 * 1024, onError: (c) => c.json({ detail: "Payload is too large.", code: "too_large" }, 413) }));
  api.use("*", sessionMiddleware);
  api.use("*", csrfMiddleware(isWebhook));
  api.use("*", async (c, next) => (isWebhook(c.req.path) ? next() : rateLimit("api_default")(c, next)));
  api.route("/", sessionRoutes);
  api.route("/auth", authRoutes);
  api.route("/hackatime", hackatimeRoutes);
  api.route("/", projectRoutes);
  api.route("/", shopRoutes);
  api.route("/", ledgerRoutes);
  api.route("/", userRoutes);
  api.route("/", webhookRoutes);
  app.route("/api/v1", api);

  // The starter participant site from the YSWS builder (site/), at /app/.
  const index = path.join(siteDir, "index.html");
  if (existsSync(index)) {
    const relRoot = path.relative(process.cwd(), siteDir) || ".";
    app.use("/static/site/*", serveStatic({ root: relRoot, rewriteRequestPath: (p) => p.replace(/^\/static\/site/, "") }));
    const page = (c: Context<AppEnv>) => c.html(readFileSync(index, "utf8"), 200, { "Cache-Control": "no-cache" });
    app.get("/app", page);
    app.get("/app/*", page);
    app.get("/", (c) => c.redirect("/app/", 302));
  }
  return app;
}
