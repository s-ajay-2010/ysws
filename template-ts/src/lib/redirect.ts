import type { Config } from "../config.js";
import type { RequestInfo } from "./request.js";

/**
 * `candidate` only when it is a safe redirect target: a same-site path, or an
 * absolute URL on this host or one of the program's own frontends (CORS
 * origins). Never `//evil.example` or `/\evil.example`.
 */
export function safeNext(candidate: string | null | undefined, req: RequestInfo, config: Config, allowFrontends = true): string | null {
  const value = (candidate ?? "").trim();
  if (!value || /[\u0000-\u001f\\]/.test(value)) return null;
  if (value.startsWith("/")) return value.startsWith("//") ? null : value;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && !(url.protocol === "http:" && !req.secure)) return null;
  const hosts = new Set([req.host, ...(allowFrontends ? config.corsAllowedOrigins.map((o) => { try { return new URL(o).host; } catch { return ""; } }) : [])]);
  return hosts.has(url.host) ? value : null;
}
