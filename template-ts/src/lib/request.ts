/** Who is calling: client IP, user agent, scheme and origin. */
import { isIP } from "node:net";
import type { Context } from "hono";
import { getConnInfo } from "@hono/node-server/conninfo";
import type { Config } from "../config.js";

export interface RequestInfo {
  ip: string | null;
  userAgent: string;
  requestId: string;
  secure: boolean;
  origin: string;
  host: string;
}

function normaliseIp(candidate: string | undefined | null): string | null {
  let value = (candidate ?? "").trim();
  if (value.startsWith("::ffff:") && isIP(value.slice(7)) === 4) value = value.slice(7);
  return isIP(value) ? value : null;
}

/**
 * The caller's IP. Forwarded headers are trusted only when the deployment
 * says a proxy sets them (TRUST_CLOUDFLARE_IP / TRUST_PROXY); otherwise a
 * client could pick its own rate-limit bucket by spoofing a header.
 */
export function clientIp(c: Context, config: Config): string | null {
  if (config.trustCloudflareIp) {
    const ip = normaliseIp(c.req.header("cf-connecting-ip"));
    if (ip) return ip;
  }
  if (config.trustProxy) {
    // The right-most entry is the one our own proxy appended.
    const forwarded = (c.req.header("x-forwarded-for") ?? "").split(",").map((s) => s.trim()).filter(Boolean);
    const ip = normaliseIp(forwarded.at(-1));
    if (ip) return ip;
  }
  try {
    return normaliseIp(getConnInfo(c).remote.address);
  } catch {
    return null; // no socket (in-process test requests)
  }
}

export function requestInfo(c: Context, config: Config, requestId: string): RequestInfo {
  const url = new URL(c.req.url);
  const forwardedProto = config.trustProxy ? c.req.header("x-forwarded-proto")?.split(",")[0]?.trim() : undefined;
  const scheme = forwardedProto === "https" || forwardedProto === "http" ? forwardedProto : url.protocol.replace(":", "");
  const host = c.req.header("host") ?? url.host;
  return {
    ip: clientIp(c, config),
    userAgent: (c.req.header("user-agent") ?? "").slice(0, 256),
    requestId,
    secure: scheme === "https",
    origin: `${scheme}://${host}`,
    host,
  };
}

/** Django-style ALLOWED_HOSTS: exact names, `.example.com` for subdomains, `*`. */
export function hostAllowed(host: string, allowed: string[]): boolean {
  if (!allowed.length) return true;
  const name = host.replace(/:\d+$/, "").replace(/^\[|\]$/g, "").toLowerCase();
  return allowed.some((pattern) => {
    const p = pattern.toLowerCase();
    if (p === "*") return true;
    if (p.startsWith(".")) return name === p.slice(1) || name.endsWith(p);
    return name === p;
  });
}
