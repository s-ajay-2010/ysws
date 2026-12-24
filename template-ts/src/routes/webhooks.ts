/**
 * Ari's decision webhook. Authenticated by HMAC signature, not a session, and
 * exempt from CSRF. Ari retries anything but a 2xx.
 */
import { Hono } from "hono";
import type { AppEnv } from "../context.js";
import { DELIVERY_HEADER, SIGNATURE_HEADER, TIMESTAMP_HEADER, verifyDelivery } from "../services/ari.js";
import { applyAriEvent } from "../services/reviews.js";

export const webhookRoutes = new Hono<AppEnv>();

// Ari caps webhook bodies at 256 KiB; anything larger is not a real delivery.
const MAX_BODY_BYTES = 256 * 1024;

webhookRoutes.post("/webhooks/ari", async (c) => {
  const deps = c.get("deps");
  const error = (code: string, detail: string, status: 400 | 401 | 413 | 422 | 503) => c.json({ detail, code }, status);
  if (!deps.config.ari.webhookSecret) return error("not_configured", "Ari webhooks are not configured.", 503);
  if (Number(c.req.header("content-length") ?? 0) > MAX_BODY_BYTES) return error("too_large", "Payload is too large.", 413);
  const rawBody = Buffer.from(await c.req.arrayBuffer());
  if (rawBody.length > MAX_BODY_BYTES) return error("too_large", "Payload is too large.", 413);

  const deliveryId = c.req.header(DELIVERY_HEADER) ?? "";
  const ok = verifyDelivery(deps.config, {
    rawBody,
    timestamp: c.req.header(TIMESTAMP_HEADER) ?? "",
    deliveryId,
    signature: c.req.header(SIGNATURE_HEADER) ?? "",
  });
  if (!ok) {
    console.warn("ari webhook rejected: bad signature");
    return error("invalid_signature", "Invalid signature.", 401);
  }
  let payload: unknown;
  try {
    payload = JSON.parse(rawBody.toString("utf8"));
  } catch {
    return error("invalid_json", "Invalid JSON.", 400);
  }
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return error("invalid_payload", "Missing event or external_id.", 422);
  const p = payload as Record<string, unknown>;
  if (!p.event || !p.external_id) return error("invalid_payload", "Missing event or external_id.", 422);
  const result = await applyAriEvent(deps, p, deliveryId);
  return c.json({ ok: true, handled: result.handled, duplicate: Boolean(result.duplicate) });
});
