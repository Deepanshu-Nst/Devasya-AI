import { createHash } from "node:crypto";

const LONE_SURROGATE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g;

/** Removes characters PostgreSQL cannot store (NUL, lone surrogates). */
export function sanitize(value: string): string {
  return value.replace(LONE_SURROGATE, "\uFFFD").replaceAll("\u0000", "");
}

/** NFKC, whitespace and control characters collapsed to single spaces, trimmed. */
export function normalizeText(value: string): string {
  return sanitize(value)
    .normalize("NFKC")
    .replace(/[\s\p{Cc}]+/gu, " ")
    .trim();
}

/** Cuts to at most `max` code points (never inside a surrogate pair). */
export function truncate(value: string, max: number): string {
  if (value.length <= max) return value;
  return Array.from(value).slice(0, max).join("");
}

/** JSON with sorted object keys, so equal values always serialise identically. */
export function canonicalJson(value: unknown): string {
  return JSON.stringify(sortKeys(value));
}

function sortKeys(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sortKeys);
  if (value !== null && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(value).sort()) {
      const item = (value as Record<string, unknown>)[key];
      if (item !== undefined) out[key] = sortKeys(item);
    }
    return out;
  }
  return value;
}

export function sha256(value: string): Buffer {
  return createHash("sha256").update(value, "utf8").digest();
}

/** Deep-copies a JSON-compatible value, sanitising every string. Non-JSON values are dropped. */
export function cleanJson(value: unknown): unknown {
  if (typeof value === "string") return sanitize(value);
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "boolean" || value === null) return value;
  if (Array.isArray(value)) return value.map((v) => cleanJson(v) ?? null);
  if (typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) {
      const cleaned = cleanJson(v);
      if (cleaned !== undefined) out[sanitize(k)] = cleaned;
    }
    return out;
  }
  return undefined;
}
