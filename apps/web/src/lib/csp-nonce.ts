/**
 * The per-request CSP nonce, for client libraries that inject <style> elements at runtime
 * (for example Mantine's `getStyleNonce` and emotion's `nonce` option). The root layout
 * renders it as <meta name="csp-nonce">. Returns undefined on the server and in tests.
 */
export function readCspNonce(): string | undefined {
  if (typeof document === "undefined") return undefined;
  return document.querySelector<HTMLMetaElement>('meta[name="csp-nonce"]')?.content || undefined;
}
