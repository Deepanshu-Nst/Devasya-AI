export interface CspOptions {
  nonce: string;
  isDev: boolean;
  /** Origins that fetch/XHR/WebSocket may reach, in addition to 'self'. */
  apiUrl: string;
  collabUrl: string;
  supabaseUrl?: string | undefined;
  sentryDsn?: string | undefined;
  siteUrl: string;
}

function originOf(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.origin === "null" ? null : parsed.origin;
  } catch {
    return null;
  }
}

/** The WebSocket origin of the API (voice): https -> wss, http -> ws. */
export function websocketOriginOf(url: string | undefined): string | null {
  const origin = originOf(url);
  if (!origin) return null;
  return origin.replace(/^http(s?):/, "ws$1:");
}

/** The Sentry ingest origin is the DSN host. */
export function sentryIngestOrigin(dsn: string | undefined): string | null {
  return originOf(dsn);
}

export function generateNonce(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

/**
 * Strict, nonce-based Content-Security-Policy.
 *
 * `style-src-attr 'unsafe-inline'` is required because React and motion render inline
 * `style=""` attributes (sidebar width, Radix popper positioning). Style *elements*
 * still need the nonce, and script execution has no inline allowance at all.
 * `'unsafe-eval'` and websocket HMR origins are added in development only.
 */
export function buildCsp(options: CspOptions): string {
  const { nonce, isDev } = options;
  const connect = new Set<string>(["'self'"]);
  for (const url of [options.apiUrl, options.collabUrl, options.supabaseUrl]) {
    const origin = originOf(url);
    if (origin) connect.add(origin);
  }
  // Voice streams audio over a WebSocket to the API origin (connect-src 'self'/http origins
  // do not reliably cover ws: in every browser, so it is listed explicitly).
  const voiceSocket = websocketOriginOf(options.apiUrl);
  if (voiceSocket) connect.add(voiceSocket);
  const sentry = sentryIngestOrigin(options.sentryDsn);
  if (sentry) connect.add(sentry);
  if (isDev) {
    connect.add("ws://localhost:*");
    connect.add("ws://127.0.0.1:*");
  }

  const formAction = new Set<string>(["'self'"]);
  const supabaseOrigin = originOf(options.supabaseUrl);
  if (supabaseOrigin) formAction.add(supabaseOrigin);

  const directives: string[] = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${isDev ? " 'unsafe-eval'" : ""}`,
    `style-src 'self' 'nonce-${nonce}'`,
    `style-src-elem 'self' 'nonce-${nonce}'`,
    "style-src-attr 'unsafe-inline'",
    // Google profile pictures come from *.googleusercontent.com.
    "img-src 'self' blob: data: https://*.googleusercontent.com",
    "font-src 'self'",
    `connect-src ${[...connect].join(" ")}`,
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    `form-action ${[...formAction].join(" ")}`,
    "frame-ancestors 'none'",
  ];
  if (new URL(options.siteUrl).protocol === "https:") {
    directives.push("upgrade-insecure-requests");
  }
  return directives.join("; ");
}
