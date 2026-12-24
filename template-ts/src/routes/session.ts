import { sql } from "drizzle-orm";
import { Hono } from "hono";
import { shopIsOpen } from "../config.js";
import type { AppEnv } from "../context.js";
import { csrfToken } from "../lib/session.js";
import { sessionUser } from "../services/accounts.js";
import { publicFields } from "../services/projects.js";

export const sessionRoutes = new Hono<AppEnv>();

/**
 * Everything a frontend needs for its first screen: the program, its rules,
 * whether the shop is open, who is signed in (or null) and a CSRF token. The
 * CSRF cookie is HttpOnly, so this is the only way a script learns the token.
 */
sessionRoutes.get("/session", async (c) => {
  const deps = c.get("deps");
  const { config } = deps;
  const r = config.rules;
  const session = c.get("session");
  const messages = session.get<{ level: string; text: string }[]>("_messages") ?? [];
  if (messages.length) session.pop("_messages");
  return c.json({
    program: config.program,
    rules: {
      lang_required: r.langRequired,
      lang_min_ratio: r.langMinRatio,
      lang_capped: r.langCapped,
      lang_capped_max_ratio: r.langCappedMaxRatio,
      source_extensions: r.sourceExtensions,
      min_source_files: r.minSourceFiles,
      min_ship_hours: r.minShipHours,
      currency_per_hour: r.currencyPerHour,
      max_hours_per_project: r.maxHoursPerProject,
      require_verification: config.requireVerification,
      hackatime_start_date: config.hackatime.startDate,
      ship_fields: publicFields(config.spec.ship_fields),
    },
    shop_open: shopIsOpen(config),
    allow_signups: config.allowSignups,
    user: await sessionUser(deps, c.get("user")),
    messages,
    csrf_token: csrfToken(c),
  });
});

sessionRoutes.get("/health", async (c) => {
  try {
    await c.get("deps").db.execute(sql`select 1`);
    return c.json({ status: "ok", database: "ok" });
  } catch {
    return c.json({ status: "degraded", database: "unavailable" }, 503);
  }
});
