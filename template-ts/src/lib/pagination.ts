/**
 * Cursor pages, shaped like DRF's: `{"next", "previous", "results"}`. The
 * cursor is the last id seen (rows are newest first), so pages stay stable
 * while rows are added.
 */
import type { Context } from "hono";

export interface Page { cursor: number | null; size: number }

export function readPage(c: Context): Page {
  const raw = c.req.query("cursor");
  const cursor = raw && /^\d{1,12}$/.test(raw) ? Number(raw) : null;
  const size = Math.min(Math.max(Number(c.req.query("page_size")) || 25, 1), 100);
  return { cursor, size };
}

/** `rows` holds up to `size + 1` rows; the extra one says there is a next page. */
export function pageBody<T extends { id: number }, O>(c: Context, rows: T[], page: Page, serialize: (row: T) => O) {
  const more = rows.length > page.size;
  const results = rows.slice(0, page.size);
  let next: string | null = null;
  if (more && results.length) {
    const url = new URL(c.req.url);
    url.searchParams.set("cursor", String(results.at(-1)!.id));
    next = url.pathname + url.search;
  }
  return { next, previous: null, results: results.map(serialize) };
}
