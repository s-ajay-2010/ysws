/**
 * Ari review platform client: one HMAC-signed JSON body per project to
 * `{ARI_API_BASE}/api/ingest/{ARI_PROGRAM_ID}`, and verification of its
 * HMAC-signed decision webhooks.
 */
import { createHmac, timingSafeEqual } from "node:crypto";
import type { Config } from "../config.js";
import { fetchWithTimeout, UpstreamError } from "../lib/http.js";

export const SIGNATURE_HEADER = "x-ari-signature";
export const TIMESTAMP_HEADER = "x-ari-timestamp";
export const DELIVERY_HEADER = "x-ari-delivery-id";

export class AriError extends UpstreamError {}

export const sign = (body: Buffer | string, secret: string): string => createHmac("sha256", secret).update(body).digest("hex");

/** JSON with sorted keys and no spaces, as Python's `json.dumps(sort_keys=True, separators=(",", ":"))`. */
export function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).filter(([, v]) => v !== undefined);
    return `{${entries.sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([k, v]) => `${JSON.stringify(k)}:${canonicalJson(v)}`).join(",")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

/** Send one project to Ari; returns its submission id. */
export async function submitShip(config: Config, payload: Record<string, unknown>): Promise<string> {
  const { programId, signingSecret, apiBase, timeoutMs } = config.ari;
  if (!programId || !signingSecret) throw new AriError("not_configured", "Ari review is not configured.", 503);
  const body = canonicalJson(payload);
  let response: Response;
  try {
    response = await fetchWithTimeout(`${apiBase}/api/ingest/${encodeURIComponent(programId)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Ari-Signature": sign(body, signingSecret) },
      body,
      timeoutMs,
    });
  } catch {
    throw new AriError("unavailable", "Ari is unreachable.");
  }
  if (response.status >= 400) throw new AriError("rejected", "Ari rejected the submission.", response.status);
  const data = (await response.json().catch(() => {
    throw new AriError("invalid_response", "Ari returned invalid JSON.");
  })) as Record<string, unknown> | null;
  const id = data && typeof data === "object" ? String(data.id ?? "") : "";
  if (!id) throw new AriError("invalid_response", "Ari returned no submission id.");
  return id;
}

/**
 * True when a webhook is fresh and signed with ARI_WEBHOOK_SECRET. The signed
 * bytes are `timestamp.delivery_id.raw_body`, so a captured delivery can't be
 * replayed with a new timestamp or against another event.
 */
export function verifyDelivery(config: Config, p: { rawBody: Buffer; timestamp: string; deliveryId: string; signature: string }, now = Date.now()): boolean {
  const secret = config.ari.webhookSecret;
  if (!secret || !p.deliveryId || !p.signature || !/^-?\d+$/.test(p.timestamp.trim())) return false;
  if (Math.abs(now / 1000 - Number(p.timestamp)) > config.ari.webhookTolerance) return false;
  const signed = Buffer.concat([Buffer.from(`${p.timestamp}.${p.deliveryId}.`, "utf8"), p.rawBody]);
  const expected = Buffer.from(sign(signed, secret), "utf8");
  const given = Buffer.from(p.signature.trim().toLowerCase(), "utf8");
  return expected.length === given.length && timingSafeEqual(expected, given);
}
