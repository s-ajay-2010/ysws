/** Errors with a client-safe `code`, answered as `{"detail", "code", ...}`. */
import type { ContentfulStatusCode } from "hono/utils/http-status";
import type { ZodError } from "zod";

export class ApiError extends Error {
  constructor(
    public readonly status: ContentfulStatusCode,
    public readonly code: string,
    public readonly detail: string,
    public readonly extra: Record<string, unknown> = {},
  ) {
    super(detail);
  }

  body(): Record<string, unknown> {
    return { detail: this.detail, code: this.code, ...this.extra };
  }
}

export const notFound = (detail = "Not found.") => new ApiError(404, "not_found", detail);
export const forbidden = (detail = "You do not have permission to perform this action.", code = "permission_denied") =>
  new ApiError(403, code, detail);
export const unauthenticated = () => new ApiError(403, "not_authenticated", "Authentication credentials were not provided.");

/** DRF's validation shape: `{field: ["message", ...]}`, 400. */
export class ValidationError extends Error {
  constructor(public readonly fields: Record<string, string[] | Record<string, string>>) {
    super("validation failed");
  }

  static fromZod(error: ZodError): ValidationError {
    const fields: Record<string, string[]> = {};
    for (const issue of error.issues) {
      const key = issue.path.length ? issue.path.join(".") : "non_field_errors";
      (fields[key] ??= []).push(issue.message);
    }
    return new ValidationError(fields);
  }
}
