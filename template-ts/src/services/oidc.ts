/**
 * Hack Club Auth OIDC client: discovery, PKCE authorization URL, code
 * exchange and ID-token verification with explicit claim checks.
 *
 * Nothing here trusts the browser: state, nonce and the PKCE verifier live in
 * the server-side session and are compared in constant time.
 */
import { createLocalJWKSet, errors as joseErrors, type JSONWebKeySet, jwtVerify } from "jose";
import type { Config } from "../config.js";
import { safeEqual } from "../lib/crypto.js";
import { fetchWithTimeout } from "../lib/http.js";

export class OIDCError extends Error {
  constructor(public readonly code: string, message: string) {
    super(message);
  }
}

export interface Provider { authorizationEndpoint: string; tokenEndpoint: string; jwksUri: string }

const ALGORITHMS = ["RS256", "PS256", "ES256"];
const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);

// Per process; Hack Club Auth's endpoints and keys change rarely.
let discoveryCache: { key: string; provider: Provider; until: number } | null = null;
const jwksCache = new Map<string, { keys: JSONWebKeySet; until: number }>();

export function clearOidcCaches(): void {
  discoveryCache = null;
  jwksCache.clear();
}

function requireHttps(config: Config, url: string, what: string): string {
  try {
    const u = new URL(url);
    if (u.protocol === "https:") return url;
    if (config.debug && u.protocol === "http:" && LOOPBACK.has(u.hostname)) return url;
  } catch {
    /* fall through */
  }
  throw new OIDCError("provider_misconfigured", `${what} must be an absolute https URL.`);
}

async function getJson(config: Config, url: string, what: string): Promise<Record<string, unknown>> {
  let response: Response;
  try {
    response = await fetchWithTimeout(url, { headers: { Accept: "application/json" }, timeoutMs: config.hackclub.timeoutMs });
  } catch {
    throw new OIDCError("provider_unavailable", "Hack Club Auth is unreachable.");
  }
  if (!response.ok) throw new OIDCError("provider_unavailable", `Could not load ${what} from Hack Club Auth.`);
  const body = await response.json().catch(() => null);
  if (!body || typeof body !== "object") throw new OIDCError("provider_unavailable", `Hack Club Auth returned invalid ${what}.`);
  return body as Record<string, unknown>;
}

export async function getProvider(config: Config): Promise<Provider> {
  const hc = config.hackclub;
  if (hc.authorizationEndpoint) {
    return {
      authorizationEndpoint: requireHttps(config, hc.authorizationEndpoint, "authorization endpoint"),
      tokenEndpoint: requireHttps(config, hc.tokenEndpoint, "token endpoint"),
      jwksUri: requireHttps(config, hc.jwksUri, "JWKS URI"),
    };
  }
  const now = Date.now();
  if (discoveryCache && discoveryCache.key === hc.issuer && discoveryCache.until > now) return discoveryCache.provider;
  const url = requireHttps(config, `${hc.issuer}/.well-known/openid-configuration`, "issuer");
  const doc = await getJson(config, url, "the discovery document");
  if (typeof doc.authorization_endpoint !== "string" || typeof doc.token_endpoint !== "string" || typeof doc.jwks_uri !== "string") {
    throw new OIDCError("provider_unavailable", "Hack Club Auth returned an incomplete discovery document.");
  }
  const provider = {
    authorizationEndpoint: requireHttps(config, doc.authorization_endpoint, "authorization endpoint"),
    tokenEndpoint: requireHttps(config, doc.token_endpoint, "token endpoint"),
    jwksUri: requireHttps(config, doc.jwks_uri, "JWKS URI"),
  };
  discoveryCache = { key: hc.issuer, provider, until: now + hc.discoveryTtl * 1000 };
  return provider;
}

export async function authorizationUrl(config: Config, p: { state: string; nonce: string; codeChallenge: string }): Promise<string> {
  const provider = await getProvider(config);
  const url = new URL(provider.authorizationEndpoint);
  const params: Record<string, string> = {
    response_type: "code",
    client_id: config.hackclub.clientId,
    redirect_uri: config.hackclub.redirectUri,
    scope: config.hackclub.scopes.join(" "),
    state: p.state,
    nonce: p.nonce,
    code_challenge: p.codeChallenge,
    code_challenge_method: "S256",
  };
  for (const [k, v] of Object.entries(params)) url.searchParams.set(k, v);
  return url.toString();
}

/** Swap an authorization code for tokens. Never logs the response body. */
export async function exchangeCode(config: Config, code: string, codeVerifier: string): Promise<{ id_token: string }> {
  const provider = await getProvider(config);
  const hc = config.hackclub;
  const form = new URLSearchParams({ grant_type: "authorization_code", code, redirect_uri: hc.redirectUri, code_verifier: codeVerifier });
  const headers: Record<string, string> = { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" };
  if (hc.tokenAuthMethod === "client_secret_basic") {
    const enc = (s: string) => encodeURIComponent(s);
    headers.Authorization = `Basic ${Buffer.from(`${enc(hc.clientId)}:${enc(hc.clientSecret)}`).toString("base64")}`;
  } else {
    form.set("client_id", hc.clientId);
    form.set("client_secret", hc.clientSecret);
  }
  let response: Response;
  try {
    response = await fetchWithTimeout(provider.tokenEndpoint, { method: "POST", headers, body: form, timeoutMs: hc.timeoutMs });
  } catch {
    throw new OIDCError("provider_unavailable", "Hack Club Auth is unreachable.");
  }
  if (!response.ok) {
    console.warn(`token exchange rejected with status ${response.status}`);
    throw new OIDCError("token_exchange_failed", "Hack Club Auth rejected the sign-in.");
  }
  const tokens = (await response.json().catch(() => null)) as Record<string, unknown> | null;
  if (!tokens || typeof tokens.id_token !== "string" || !tokens.id_token) {
    throw new OIDCError("token_exchange_failed", "Hack Club Auth returned no identity token.");
  }
  return { id_token: tokens.id_token };
}

async function loadJwks(config: Config, uri: string, refresh: boolean): Promise<JSONWebKeySet> {
  const cached = jwksCache.get(uri);
  if (!refresh && cached && cached.until > Date.now()) return cached.keys;
  const doc = await getJson(config, uri, "signing keys");
  if (!Array.isArray(doc.keys) || !doc.keys.length) throw new OIDCError("provider_unavailable", "Hack Club Auth returned no signing keys.");
  const keys = doc as unknown as JSONWebKeySet;
  jwksCache.set(uri, { keys, until: Date.now() + config.hackclub.jwksTtl * 1000 });
  return keys;
}

async function decode(config: Config, idToken: string): Promise<Record<string, unknown>> {
  const provider = await getProvider(config);
  for (const refresh of [false, true]) {
    // The second pass re-fetches the keys, which covers a key rotation.
    const keys = createLocalJWKSet(await loadJwks(config, provider.jwksUri, refresh));
    try {
      const { payload } = await jwtVerify(idToken, keys, { algorithms: ALGORITHMS, clockTolerance: config.hackclub.clockSkew });
      return payload as Record<string, unknown>;
    } catch (err) {
      if (err instanceof joseErrors.JWTExpired) throw new OIDCError("token_expired", "The sign-in token has expired.");
      if (err instanceof joseErrors.JWTClaimValidationFailed) throw new OIDCError("invalid_id_token", "The identity token could not be verified.");
    }
  }
  throw new OIDCError("invalid_id_token", "The identity token could not be verified.");
}

/** Check issuer, audience, nonce, timestamps and subject. */
export function validateClaims(config: Config, claims: Record<string, unknown>, nonce: string): Record<string, unknown> {
  const expectedIssuer = config.hackclub.issuer;
  if (!expectedIssuer || String(claims.iss ?? "").replace(/\/+$/, "") !== expectedIssuer) {
    throw new OIDCError("issuer_mismatch", "The identity token came from an unexpected issuer.");
  }
  const clientId = config.hackclub.clientId;
  const aud = claims.aud;
  const audiences = typeof aud === "string" ? [aud] : Array.isArray(aud) ? aud.map(String) : [];
  if (!clientId || !audiences.includes(clientId)) throw new OIDCError("audience_mismatch", "The identity token was not issued for this app.");
  if (claims.azp !== undefined && claims.azp !== null && String(claims.azp) !== clientId) {
    throw new OIDCError("audience_mismatch", "The identity token was not issued for this app.");
  }
  if (!safeEqual(String(claims.nonce ?? ""), nonce)) {
    throw new OIDCError("nonce_mismatch", "The sign-in response did not match this browser session.");
  }
  const now = Math.floor(Date.now() / 1000);
  const skew = config.hackclub.clockSkew;
  const exp = Number(claims.exp);
  if (!Number.isFinite(exp)) throw new OIDCError("invalid_id_token", "The identity token is missing timestamps.");
  if (exp + skew < now) throw new OIDCError("token_expired", "The sign-in token has expired.");
  if (claims.iat !== undefined && Number(claims.iat) - skew > now) throw new OIDCError("invalid_id_token", "The identity token is not valid yet.");
  const sub = claims.sub;
  if (typeof sub !== "string" || !sub.trim() || sub.length > 191) throw new OIDCError("missing_subject", "The identity token has no usable subject.");
  return claims;
}

/** The back-channel half of sign-in: exchange the code, verify the ID token. */
export async function authenticateCode(config: Config, code: string, codeVerifier: string, nonce: string): Promise<Record<string, unknown>> {
  const { id_token } = await exchangeCode(config, code, codeVerifier);
  return validateClaims(config, await decode(config, id_token), nonce);
}
