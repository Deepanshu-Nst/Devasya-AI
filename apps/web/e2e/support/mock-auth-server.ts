/**
 * SIMULATED Supabase Auth (GoTrue) for end-to-end tests only. There is NO Google here:
 * the "OAuth provider" is an account chooser page listing four generated test users (c has an unverified e-mail).
 *
 * It implements exactly the endpoints @supabase/auth-js 2.120 uses for the PKCE sign-in
 * flow of this app, and signs ES256 access tokens with a key generated at startup:
 *
 *   GET  /auth/v1/authorize                       account chooser (simulated OAuth)
 *   GET  /auth/v1/authorize/select                chooser result -> redirect_to?code=...
 *   POST /auth/v1/token?grant_type=pkce           code + code_verifier -> session
 *   POST /auth/v1/token?grant_type=refresh_token  rotating refresh
 *   GET  /auth/v1/user                            user for a bearer token
 *   POST /auth/v1/logout                          revoke the session
 *   GET  /auth/v1/.well-known/jwks.json           public key
 *   GET  /auth/v1/health, GET /__mock/users       test helpers
 *
 * Run: node --experimental-strip-types e2e/support/mock-auth-server.ts
 * Nothing here is used by production code, and no key or token is ever committed.
 */
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { pathToFileURL } from "node:url";

import { SignJWT, exportJWK, generateKeyPair, type JWK } from "jose";

export interface MockUser {
  key: "a" | "b" | "c" | "d" | "e" | "f";
  id: string;
  email: string;
  fullName: string;
  /** False simulates an account whose e-mail address was never confirmed. */
  emailVerified: boolean;
}

export interface MockAuthOptions {
  port: number;
  /** Public base URL used as the token issuer root, e.g. http://127.0.0.1:54329 */
  baseUrl: string;
  /** Origins that may receive the redirect_to and call the API from a browser. */
  allowedOrigins: string[];
  accessTokenTtlSeconds: number;
}

interface Session {
  id: string;
  userId: string;
  currentRefreshToken: string;
  revoked: boolean;
}

const b64url = (buf: Buffer): string => buf.toString("base64url");

function json(res: ServerResponse, status: number, body: unknown): void {
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(body));
}

function authError(res: ServerResponse, status: number, errorCode: string, msg: string): void {
  json(res, status, { code: status, error_code: errorCode, msg });
}

async function readJson(req: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) chunks.push(chunk as Buffer);
  const text = Buffer.concat(chunks).toString("utf8");
  if (!text) return {};
  const parsed: unknown = JSON.parse(text);
  return typeof parsed === "object" && parsed !== null ? (parsed as Record<string, unknown>) : {};
}

const escapeHtml = (value: string): string =>
  value.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export async function startMockAuthServer(
  options: MockAuthOptions,
): Promise<{ server: Server; users: MockUser[]; close: () => Promise<void> }> {
  const issuer = `${options.baseUrl}/auth/v1`;
  const { publicKey, privateKey } = await generateKeyPair("ES256", { extractable: true });
  const kid = randomUUID();
  const publicJwk: JWK = { ...(await exportJWK(publicKey)), kid, alg: "ES256", use: "sig" };

  const suffix = randomBytes(4).toString("hex");
  const users: MockUser[] = [
    {
      key: "a",
      // Optional fixed id (E2E: the evaluation dashboard allow-list needs a known user id).
      id: process.env.MOCK_AUTH_USER_A_ID ?? randomUUID(),
      email: `alice.${suffix}@example.test`,
      fullName: "Alice Tester",
      emailVerified: true,
    },
    {
      key: "b",
      id: randomUUID(),
      email: `bob.${suffix}@example.test`,
      fullName: "Bob Tester",
      emailVerified: true,
    },
    {
      // Signs in fine, but its e-mail address is not confirmed (invitation accept must refuse).
      key: "c",
      id: randomUUID(),
      email: `carol.${suffix}@example.test`,
      fullName: "Carol Unverified",
      emailVerified: false,
    },
    {
      key: "d",
      id: randomUUID(),
      email: `dave.${suffix}@example.test`,
      fullName: "Dave Tester",
      emailVerified: true,
    },
    // M9 journeys: first-time users whose workspaces no other spec touches.
    {
      key: "e",
      id: randomUUID(),
      email: `erin.${suffix}@example.test`,
      fullName: "Erin Newcomer",
      emailVerified: true,
    },
    {
      key: "f",
      id: randomUUID(),
      email: `frank.${suffix}@example.test`,
      fullName: "Frank Explorer",
      emailVerified: true,
    },
  ];

  const pendingAuthorizations = new Map<
    string,
    { redirectTo: string; challenge: string; method: string }
  >();
  const codes = new Map<
    string,
    { userId: string; challenge: string; method: string; at: number }
  >();
  const sessions = new Map<string, Session>();
  const refreshIndex = new Map<string, string>(); // refresh token -> session id

  const userById = (id: string): MockUser | undefined => users.find((u) => u.id === id);

  function userObject(user: MockUser) {
    const now = new Date().toISOString();
    return {
      id: user.id,
      aud: "authenticated",
      role: "authenticated",
      email: user.email,
      email_confirmed_at: user.emailVerified ? now : null,
      phone: "",
      app_metadata: { provider: "google", providers: ["google"] },
      user_metadata: { email: user.email, full_name: user.fullName, name: user.fullName },
      identities: [],
      created_at: now,
      updated_at: now,
      is_anonymous: false,
    };
  }

  async function issueSession(session: Session, user: MockUser) {
    const now = Math.floor(Date.now() / 1000);
    const exp = now + options.accessTokenTtlSeconds;
    const accessToken = await new SignJWT({
      email: user.email,
      phone: "",
      role: "authenticated",
      aal: "aal1",
      session_id: session.id,
      is_anonymous: false,
      app_metadata: { provider: "google", providers: ["google"] },
      user_metadata: { email: user.email, full_name: user.fullName, name: user.fullName },
    })
      .setProtectedHeader({ alg: "ES256", kid, typ: "JWT" })
      .setIssuer(issuer)
      .setAudience("authenticated")
      .setSubject(user.id)
      .setIssuedAt(now)
      .setExpirationTime(exp)
      .sign(privateKey);
    const refreshToken = b64url(randomBytes(18));
    refreshIndex.delete(session.currentRefreshToken);
    session.currentRefreshToken = refreshToken;
    refreshIndex.set(refreshToken, session.id);
    return {
      access_token: accessToken,
      token_type: "bearer",
      expires_in: options.accessTokenTtlSeconds,
      expires_at: exp,
      refresh_token: refreshToken,
      user: userObject(user),
    };
  }

  function sessionFromBearer(req: IncomingMessage): { session: Session; user: MockUser } | null {
    const header = req.headers.authorization ?? "";
    const token = header.startsWith("Bearer ") ? header.slice(7) : "";
    if (!token) return null;
    const payload = JSON.parse(
      Buffer.from(token.split(".")[1] ?? "", "base64url").toString("utf8"),
    ) as {
      session_id?: string;
      sub?: string;
    };
    const session = payload.session_id ? sessions.get(payload.session_id) : undefined;
    const user = payload.sub ? userById(payload.sub) : undefined;
    return session && !session.revoked && user ? { session, user } : null;
  }

  function cors(req: IncomingMessage, res: ServerResponse): void {
    const origin = req.headers.origin;
    if (origin && options.allowedOrigins.includes(origin)) {
      res.setHeader("Access-Control-Allow-Origin", origin);
      res.setHeader("Vary", "Origin");
      res.setHeader(
        "Access-Control-Allow-Headers",
        "authorization, apikey, content-type, x-client-info, x-supabase-api-version",
      );
      res.setHeader("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS");
    }
  }

  function chooserPage(requestId: string): string {
    const items = users
      .map(
        (u) =>
          `<li><a data-testid="choose-user-${u.key}" href="/auth/v1/authorize/select?req=${requestId}&amp;user=${u.key}">` +
          `<strong>${escapeHtml(u.fullName)} (${u.key.toUpperCase()})</strong><br><small>${escapeHtml(u.email)}</small></a></li>`,
      )
      .join("");
    return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Simulated OAuth</title>
<style>body{font-family:system-ui;max-width:28rem;margin:4rem auto;padding:0 1rem}li{list-style:none;margin:.5rem 0}
a{display:block;padding:.75rem 1rem;border:1px solid #ccc;border-radius:.5rem;text-decoration:none;color:#111}
.banner{background:#fff3cd;border:1px solid #e0c36a;padding:.5rem 1rem;border-radius:.5rem}</style></head>
<body><p class="banner">SIMULATED OAuth for automated tests. This is not Google.</p>
<h1>Choose a test account</h1><ul>${items}</ul></body></html>`;
  }

  const server = createServer((req, res) => {
    void handle(req, res).catch(() =>
      authError(res, 500, "unexpected_failure", "mock auth failure"),
    );
  });

  async function handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    cors(req, res);
    const url = new URL(req.url ?? "/", options.baseUrl);
    const path = url.pathname;
    const method = req.method ?? "GET";

    if (method === "OPTIONS") {
      res.writeHead(204);
      res.end();
      return;
    }
    if (path === "/auth/v1/health") return json(res, 200, { status: "ok", simulated: true });
    if (path === "/__mock/users") {
      return json(
        res,
        200,
        users.map(({ key, id, email, fullName, emailVerified }) => ({
          key,
          id,
          email,
          fullName,
          emailVerified,
        })),
      );
    }
    if (path === "/auth/v1/.well-known/jwks.json") return json(res, 200, { keys: [publicJwk] });

    if (path === "/auth/v1/authorize" && method === "GET") {
      const redirectTo = url.searchParams.get("redirect_to") ?? "";
      const challenge = url.searchParams.get("code_challenge") ?? "";
      let redirectOrigin = "";
      try {
        redirectOrigin = new URL(redirectTo).origin;
      } catch {
        // falls through to the 400 below
      }
      if (!options.allowedOrigins.includes(redirectOrigin) || !challenge) {
        res.writeHead(400, { "Content-Type": "text/plain" });
        res.end("redirect_to is not allowed or code_challenge is missing");
        return;
      }
      const requestId = b64url(randomBytes(12));
      pendingAuthorizations.set(requestId, {
        redirectTo,
        challenge,
        method: (url.searchParams.get("code_challenge_method") ?? "s256").toLowerCase(),
      });
      res.writeHead(200, {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      });
      res.end(chooserPage(requestId));
      return;
    }

    if (path === "/auth/v1/authorize/select" && method === "GET") {
      const pending = pendingAuthorizations.get(url.searchParams.get("req") ?? "");
      const user = users.find((u) => u.key === url.searchParams.get("user"));
      if (!pending || !user) {
        res.writeHead(400, { "Content-Type": "text/plain" });
        res.end("unknown authorization request");
        return;
      }
      pendingAuthorizations.delete(url.searchParams.get("req") ?? "");
      const code = b64url(randomBytes(18));
      codes.set(code, {
        userId: user.id,
        challenge: pending.challenge,
        method: pending.method,
        at: Date.now(),
      });
      const target = new URL(pending.redirectTo);
      target.searchParams.set("code", code);
      res.writeHead(302, { Location: target.toString(), "Cache-Control": "no-store" });
      res.end();
      return;
    }

    if (path === "/auth/v1/token" && method === "POST") {
      const grant = url.searchParams.get("grant_type");
      const body = await readJson(req);
      if (grant === "pkce") {
        const entry = codes.get(String(body.auth_code ?? ""));
        codes.delete(String(body.auth_code ?? "")); // single use
        const verifier = String(body.code_verifier ?? "");
        const expected =
          entry?.method === "plain"
            ? verifier
            : b64url(createHash("sha256").update(verifier).digest());
        if (!entry || Date.now() - entry.at > 60_000 || expected !== entry.challenge) {
          return authError(res, 400, "flow_state_not_found", "invalid flow state or code verifier");
        }
        const user = userById(entry.userId);
        if (!user) return authError(res, 400, "user_not_found", "user not found");
        const session: Session = {
          id: randomUUID(),
          userId: user.id,
          currentRefreshToken: "",
          revoked: false,
        };
        sessions.set(session.id, session);
        return json(res, 200, await issueSession(session, user));
      }
      if (grant === "refresh_token") {
        const sessionId = refreshIndex.get(String(body.refresh_token ?? ""));
        const session = sessionId ? sessions.get(sessionId) : undefined;
        const user = session ? userById(session.userId) : undefined;
        if (!session || session.revoked || !user) {
          return authError(res, 400, "refresh_token_not_found", "Invalid Refresh Token");
        }
        return json(res, 200, await issueSession(session, user));
      }
      return authError(res, 400, "validation_failed", "unsupported grant_type");
    }

    if (path === "/auth/v1/user" && method === "GET") {
      const found = sessionFromBearer(req);
      if (!found) return authError(res, 401, "bad_jwt", "invalid or revoked token");
      return json(res, 200, userObject(found.user));
    }

    if (path === "/auth/v1/logout" && method === "POST") {
      const found = sessionFromBearer(req);
      if (found) found.session.revoked = true;
      res.writeHead(204);
      res.end();
      return;
    }

    res.writeHead(404, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ code: 404, error_code: "not_found", msg: "not implemented in mock" }));
  }

  await new Promise<void>((resolve) => server.listen(options.port, "127.0.0.1", resolve));
  return {
    server,
    users,
    close: () => new Promise<void>((resolve) => server.close(() => resolve())),
  };
}

const isMain =
  process.argv[1] !== undefined && import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) {
  const port = Number(process.env.MOCK_AUTH_PORT ?? 54329);
  const { users } = await startMockAuthServer({
    port,
    baseUrl: `http://127.0.0.1:${port}`,
    allowedOrigins: (process.env.MOCK_AUTH_ALLOWED_ORIGINS ?? "http://localhost:3000").split(","),
    accessTokenTtlSeconds: Number(process.env.MOCK_AUTH_ACCESS_TTL_SECONDS ?? 3600),
  });
  console.log(
    `[mock-auth] SIMULATED Supabase Auth on :${port} (no Google). Users: ${users.length}`,
  );
}
