/** `fetch` with a hard timeout and no redirects followed. */
export class UpstreamError extends Error {
  constructor(public readonly code: string, message: string, public readonly status?: number) {
    super(message);
  }
}

export async function fetchWithTimeout(url: string, init: RequestInit & { timeoutMs: number }): Promise<Response> {
  const { timeoutMs, ...rest } = init;
  return fetch(url, { redirect: "manual", ...rest, signal: AbortSignal.timeout(timeoutMs) });
}

/** Parse a JSON body, or throw `UpstreamError("invalid_response")`. */
export async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    throw new UpstreamError("invalid_response", "returned invalid JSON");
  }
}
