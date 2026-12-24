/**
 * GitHub REST client for the project check. Repository URLs supplied by users
 * are reduced to owner/repo; nothing else of theirs becomes part of a URL.
 */
import type { Config } from "../config.js";
import { fetchWithTimeout, UpstreamError } from "../lib/http.js";

export class GitHubError extends UpstreamError {}

const OWNER_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/;
const REPO_RE = /^[A-Za-z0-9._-]{1,100}$/;
const HOSTS = new Set(["github.com", "www.github.com"]);

export interface RepoRef { owner: string; repo: string; slug: string }

export function parseRepoUrl(value: string): RepoRef {
  let url: URL;
  try {
    url = new URL((value ?? "").trim());
  } catch {
    throw new GitHubError("invalid_url", "Invalid repository URL.");
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") throw new GitHubError("invalid_url", "Repository URL must use http or https.");
  if (!HOSTS.has(url.hostname.toLowerCase())) throw new GitHubError("invalid_url", "Only github.com repositories are allowed.");
  if (url.username || url.password) throw new GitHubError("invalid_url", "Repository URL must not contain credentials.");
  if (url.port && url.port !== "80" && url.port !== "443") throw new GitHubError("invalid_url", "Repository URL must not specify a port.");
  const segments = url.pathname.split("/").filter(Boolean);
  if (segments.length < 2) throw new GitHubError("invalid_url", "Repository URL must include an owner and a repository.");
  const owner = segments[0]!;
  let repo = segments[1]!;
  if (repo.toLowerCase().endsWith(".git")) repo = repo.slice(0, -4);
  if (!OWNER_RE.test(owner) || repo === "." || repo === ".." || !REPO_RE.test(repo)) throw new GitHubError("invalid_url", "Invalid owner or repository name.");
  return { owner, repo, slug: `${owner}/${repo}` };
}

async function get(config: Config, path: string): Promise<unknown> {
  const headers: Record<string, string> = { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ysws-backend" };
  if (config.github.token) headers.Authorization = `Bearer ${config.github.token}`;
  let response: Response;
  try {
    response = await fetchWithTimeout(`${config.github.apiBase}${path}`, { headers, timeoutMs: config.github.timeoutMs });
  } catch {
    throw new GitHubError("unavailable", "GitHub is unreachable.");
  }
  if (response.status === 404) throw new GitHubError("not_found", "Repository not found (is it public?).", 404);
  if (response.status === 403 || response.status === 429) throw new GitHubError("rate_limited", "GitHub rate limit reached.", response.status);
  if (!response.ok) throw new GitHubError("request_failed", "GitHub rejected the request.", response.status);
  return response.json().catch(() => {
    throw new GitHubError("invalid_response", "GitHub returned invalid JSON.");
  });
}

/** Byte counts per language. */
export async function getLanguages(config: Config, ref: RepoRef): Promise<Record<string, number>> {
  const data = await get(config, `/repos/${ref.slug}/languages`);
  const out: Record<string, number> = {};
  if (data && typeof data === "object") for (const [k, v] of Object.entries(data)) if (typeof v === "number") out[k] = v;
  return out;
}

/** Every file path at HEAD. */
export async function getTree(config: Config, ref: RepoRef): Promise<string[]> {
  const data = (await get(config, `/repos/${ref.slug}/git/trees/HEAD?recursive=1`)) as { tree?: unknown } | null;
  const tree = Array.isArray(data?.tree) ? data.tree : [];
  return tree
    .filter((i): i is { type: string; path: string } => !!i && typeof i === "object" && (i as { type?: unknown }).type === "blob" && typeof (i as { path?: unknown }).path === "string")
    .map((i) => i.path);
}
