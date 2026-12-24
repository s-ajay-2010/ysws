import type { Context } from "hono";
import type { z } from "zod";
import { ApiError, ValidationError } from "./errors.js";

/** Parse a JSON body against `schema`; DRF-shaped 400s on failure. */
export async function parseBody<S extends z.ZodType>(c: Context, schema: S): Promise<z.output<S>> {
  let data: unknown;
  try {
    data = await c.req.json();
  } catch {
    throw new ApiError(400, "parse_error", "JSON parse error.");
  }
  const result = schema.safeParse(data);
  if (!result.success) throw ValidationError.fromZod(result.error);
  return result.data;
}

/** A positive integer path parameter, or a 404. */
export function idParam(c: Context, name = "id"): number {
  const raw = c.req.param(name) ?? "";
  if (!/^\d{1,9}$/.test(raw)) throw new ApiError(404, "not_found", "Not found.");
  return Number(raw);
}
