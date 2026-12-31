/**
 * SIMULATED OpenAI-compatible LLM for end-to-end tests only. No model runs here.
 *
 *   POST /v1/chat/completions   streaming (`stream: true`, SSE chunks) and non-streaming
 *   GET  /health                liveness
 *   GET  /__mock/stats          request counters (no prompt content is kept)
 *
 * It is deterministic: the answer is built from the evidence it receives. The first evidence
 * sentence is repeated and cited with the first supplied labels ([S1], and [S2] when there
 * is a second block). Markers in the question change the behaviour:
 *
 *   [[mock:fabricate]]  also cite a label that was never supplied ([S99])
 *   [[mock:no-info]]    answer that the workspace lacks the information (no citations)
 *   [[mock:slow]]       send chunks slowly (400 ms), to test cancellation
 *   [[mock:error]]      respond 500
 *
 * AGENT MODE (apps/api/src/devasya_api/agents/prompts.py): requests whose system prompt is the
 * agent's planner, tool selector or summarizer get scripted JSON replies. The script is the
 * user's request itself, using directives (see `parseDirectives`):
 *
 *   [[agent:search <query>]]                         search_workspace
 *   [[agent:append <pageId> | <markdown>]]           append_to_page (\n = newline)
 *   [[agent:update <pageId> | <old> | <new>]]        get_page_blocks, then prepare_page_changes
 *   [[agent:rename <pageId> | <title>]]              rename_page
 *   [[agent:slow]]                                   1.5 s delay on every agent reply
 *   [[agent:invalid-plan]]                           the planner never returns valid JSON
 *   [[agent:flaky-plan]]                             the planner's first two replies are invalid
 *
 * A request without directives gets a one-step plan with no tool.
 *
 * MULTI-AGENT MODE (apps/api/src/devasya_api/agents/multi/prompts.py): the supervisor, the
 * worker agents (research, knowledge, planning, execution) and the aggregator get scripted
 * JSON from `buildMultiAgentReply`, driven by the same directives: research calls
 * search_workspace for `[[agent:search ...]]` and reports the first evidence it got as a
 * cited fact; execution proposes `[[agent:append ...]]`; the aggregator repeats the first
 * evidence excerpt with its label (so the deterministic verification passes). Verification
 * itself makes no LLM call.
 *
 * Run: node --experimental-strip-types e2e/support/mock-llm-server.ts
 * Nothing here is used by production code.
 */
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { pathToFileURL } from "node:url";

export interface MockLlmOptions {
  port: number;
  /** Delay between streamed chunks. */
  chunkDelayMs: number;
}

export interface MockLlmStats {
  requests: number;
  streamed: number;
  aborted: number;
}

interface ChatMessage {
  role: string;
  content: string;
}

const NO_INFO = "The workspace does not contain this information.";
export const GENERAL_PREFIX = "Simulated general answer about";
const MAX_BODY_BYTES = 1_000_000;

export function unescapeMarkup(value: string): string {
  return value.replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
}

export interface Evidence {
  label: string;
  text: string;
}

export function parseEvidence(userContent: string): Evidence[] {
  const blocks: Evidence[] = [];
  const pattern = /<evidence id="(S\d+)"[^>]*>\n([\s\S]*?)\n<\/evidence>/g;
  for (const match of userContent.matchAll(pattern)) {
    blocks.push({ label: match[1] as string, text: unescapeMarkup(match[2] as string) });
  }
  return blocks;
}

export function parseQuestion(userContent: string): string {
  const match = /<question>\n([\s\S]*?)\n<\/question>/.exec(userContent);
  return unescapeMarkup(match?.[1] ?? "");
}

function firstSentence(text: string): string {
  const flat = text.replace(/\s+/g, " ").trim();
  const end = /[.!?](?=\s|$)/.exec(flat);
  return end ? flat.slice(0, end.index + 1) : flat.slice(0, 200);
}

export function buildAnswer(messages: ChatMessage[]): {
  text: string;
  slow: boolean;
  error: boolean;
} {
  const user = [...messages].reverse().find((m) => m.role === "user")?.content ?? "";
  const question = parseQuestion(user);
  const evidence = parseEvidence(user);
  const slow = question.includes("[[mock:slow]]");
  const error = question.includes("[[mock:error]]");
  const system = messages.find((m) => m.role === "system")?.content ?? "";
  if (evidence.length === 0 && system.includes("found nothing relevant")) {
    // V0/V1 hybrid mode, nothing retrieved: a simulated general-knowledge answer.
    return { text: `${GENERAL_PREFIX} ${question.replace(/\?+$/, "")}.`, slow, error };
  }
  if (question.includes("[[mock:no-info]]") || evidence.length === 0) {
    return { text: `${NO_INFO}\nConfidence: low`, slow, error };
  }
  const cited = evidence.slice(0, 2);
  const parts = cited.map((e) => `${firstSentence(e.text).replace(/[.!?]$/, "")} [${e.label}].`);
  let text = `According to the notes: ${parts.join(" ")}`;
  if (question.includes("[[mock:fabricate]]")) {
    text += " This was confirmed in an external report [S99].";
  }
  return { text: `${text}\nConfidence: medium`, slow, error };
}

// --------------------------------------------------------------------------- agent mode
export interface Directive {
  kind: "search" | "append" | "update" | "rename";
  args: string[];
}

/** Directives in request order. Unknown directive names are ignored. */
export function parseDirectives(request: string): Directive[] {
  const out: Directive[] = [];
  for (const match of request.matchAll(/\[\[agent:([a-z-]+)\s*([\s\S]*?)\]\]/g)) {
    const kind = match[1] as string;
    if (kind !== "search" && kind !== "append" && kind !== "update" && kind !== "rename") continue;
    const args = (match[2] as string).split(" | ").map((a) => a.trim().replaceAll("\\n", "\n"));
    out.push({ kind, args });
  }
  return out;
}

export function stepTitle(d: Directive): string {
  switch (d.kind) {
    case "search":
      return `Search the workspace for "${d.args[0]}"`;
    case "append":
      return `Propose appending "${(d.args[1] ?? "").split("\n")[0]}" to the page`;
    case "update":
      return `Propose changing "${d.args[1]}" to "${d.args[2]}"`;
    case "rename":
      return `Propose renaming the page to "${d.args[1]}"`;
  }
}

function stepTools(d: Directive): (string | null)[] {
  switch (d.kind) {
    case "search":
      return ["search_workspace"];
    case "append":
      return ["append_to_page"];
    case "update":
      return ["get_page_blocks", "prepare_page_changes"];
    case "rename":
      return ["rename_page"];
  }
}

/** The plan: (title, tool) per step. `update` needs a read step before its proposal. */
export function planFor(request: string): { title: string; tool: string | null }[] {
  const directives = parseDirectives(request);
  if (directives.length === 0) return [{ title: "Review the request", tool: null }];
  return directives.flatMap((d) =>
    stepTools(d).map((tool, i, all) => ({
      title: all.length > 1 && i === 0 ? `Read the page before: ${stepTitle(d)}` : stepTitle(d),
      tool,
    })),
  );
}

/** Conversation-title prompt (apps/api ask/titles.py): a short title from the question. */
export function isTitleRequest(messages: ChatMessage[]): boolean {
  const system = messages.find((m) => m.role === "system")?.content ?? "";
  return system.startsWith("You name chat conversations");
}

export function buildTitle(messages: ChatMessage[]): string {
  const user = messages.find((m) => m.role === "user")?.content ?? "";
  const question = /<user_message>\n([\s\S]*?)\n<\/user_message>/.exec(user)?.[1] ?? "";
  const words = question
    .replace(/\[\[[^\]]*\]\]/g, "")
    .replace(/[^\p{L}\p{N}\s-]/gu, "")
    .split(/\s+/)
    .filter(
      (w) =>
        w.length > 2 && !/^(what|when|where|who|why|how|does|the|and|for|about|tell)$/i.test(w),
    )
    .slice(0, 4);
  return words.length > 0 ? `Simulated title: ${words.join(" ")}` : "Greeting";
}

export function isAgentRequest(messages: ChatMessage[]): boolean {
  const system = messages.find((m) => m.role === "system")?.content ?? "";
  return (
    system.includes("Devasya's workspace agent") ||
    system.includes("Devasya's multi-agent workflow")
  );
}

export function isMultiAgentRequest(messages: ChatMessage[]): boolean {
  const system = messages.find((m) => m.role === "system")?.content ?? "";
  return system.includes("Devasya's multi-agent workflow");
}

function firstEvidence(userContent: string): { label: string; text: string } | null {
  const match = /\[(S\d+)\] page: [^\n]*\n([^\n<]+)/.exec(userContent);
  if (!match) return null;
  return { label: match[1] as string, text: unescapeMarkup((match[2] as string).trim()) };
}

/** Scripted JSON for the supervisor graph (supervisor, worker agents, aggregator). */
export function buildMultiAgentReply(messages: ChatMessage[]): AgentReply {
  const system = messages.find((m) => m.role === "system")?.content ?? "";
  const user = [...messages].reverse().find((m) => m.role === "user")?.content ?? "";
  const request = agentRequestText(messages);
  const slow = request.includes("[[agent:slow]]");
  const reply = (value: unknown): AgentReply => ({ text: JSON.stringify(value), slow });
  const directives = parseDirectives(request);
  const search = directives.find((d) => d.kind === "search");
  const append = directives.find((d) => d.kind === "append");

  if (system.includes("You are the supervisor of")) {
    const subtasks: Record<string, unknown>[] = [
      { key: "research", agent: "research", title: "Gather evidence" },
    ];
    if (append) {
      subtasks.push({
        key: "execute",
        agent: "execution",
        title: stepTitle(append),
        depends_on: ["research"],
      });
    }
    return reply({ subtasks, rationale: "mock decomposition" });
  }

  if (system.includes("You are the aggregator of")) {
    const evidence = firstEvidence(user);
    const text = evidence
      ? `${firstSentence(evidence.text).replace(/[.!?]$/, "")} [${evidence.label}].`
      : "I found no supporting workspace evidence.";
    return reply({ text, citations: evidence ? [evidence.label] : [] });
  }

  const agent = /You are the (\w+) agent of/.exec(system)?.[1] ?? "";
  const iteration = Number(/^Iteration: (\d+)$/m.exec(user)?.[1] ?? "0");
  const offered = (name: string): boolean => system.includes(`- name: ${name}\n`);
  const finish = (output: unknown): AgentReply => reply({ action: "finish", output });
  switch (agent) {
    case "research": {
      if (iteration === 0 && offered("search_workspace")) {
        const query = search?.args[0] ?? request.slice(0, 100);
        return reply({
          action: "tool",
          tool: "search_workspace",
          arguments: { query, top_k: 5 },
        });
      }
      const evidence = firstEvidence(user);
      return finish({
        facts: evidence
          ? [{ statement: firstSentence(evidence.text), evidence_refs: [evidence.label] }]
          : [],
        entities: [],
      });
    }
    case "planning":
      return finish({
        objective: request.slice(0, 200) || "The request",
        tasks: [{ key: "a", title: append ? stepTitle(append) : "Review the request" }],
      });
    case "execution":
      if (iteration === 0 && append && offered("append_to_page")) {
        return reply({
          action: "tool",
          tool: "append_to_page",
          arguments: {
            page_id: append.args[0],
            content_markdown: append.args[1] ?? "",
            summary: `Append "${(append.args[1] ?? "").split("\n")[0]}" to the page`,
          },
        });
      }
      return finish({ summary: "Done." });
    default: // knowledge
      return finish({});
  }
}

function agentRequestText(messages: ChatMessage[]): string {
  const user = messages.find((m) => m.role === "user")?.content ?? "";
  const match = /<user_request>\n([\s\S]*?)\n<\/user_request>/.exec(user);
  return unescapeMarkup(match?.[1] ?? "");
}

function observedBlocks(
  userContent: string,
): { block_id: string; text: string; fingerprint: string | null }[] {
  const blocks: { block_id: string; text: string; fingerprint: string | null }[] = [];
  const pattern =
    /<untrusted_data source="tool:get_page_blocks[^"]*">\n([\s\S]*?)\n<\/untrusted_data>/g;
  for (const match of userContent.matchAll(pattern)) {
    try {
      const parsed = JSON.parse(unescapeMarkup(match[1] as string)) as {
        blocks?: { block_id: string; text: string; fingerprint: string | null }[];
      };
      blocks.push(...(parsed.blocks ?? []));
    } catch {
      // A truncated observation: no blocks to choose from.
    }
  }
  return blocks;
}

const agentPlannerCalls = new Map<string, number>();

export interface AgentReply {
  text: string;
  slow: boolean;
}

/** Scripted JSON for the planner / tool-selector / summarizer prompts. */
export function buildAgentReply(messages: ChatMessage[]): AgentReply {
  const system = messages.find((m) => m.role === "system")?.content ?? "";
  const user = messages.find((m) => m.role === "user")?.content ?? "";
  const request = agentRequestText(messages);
  const slow = request.includes("[[agent:slow]]");
  const reply = (value: unknown): AgentReply => ({ text: JSON.stringify(value), slow });

  if (system.includes("You are the planner")) {
    const calls = (agentPlannerCalls.get(request) ?? 0) + 1;
    agentPlannerCalls.set(request, calls);
    if (request.includes("[[agent:invalid-plan]]")) return { text: "I cannot plan this.", slow };
    if (request.includes("[[agent:flaky-plan]]") && calls <= 2) {
      return { text: "Let me think about it...", slow };
    }
    return reply({ steps: planFor(request) });
  }

  if (system.includes("You choose the arguments")) {
    const tool = /^Tool: (\S+)/m.exec(system)?.[1] ?? "";
    const step = /^Current step: (.*)$/m.exec(user)?.[1] ?? "";
    const directive = parseDirectives(request).find((d) => step.endsWith(stepTitle(d)));
    const args = directive?.args ?? [];
    switch (tool) {
      case "search_workspace":
        return reply({ tool, arguments: { query: args[0] ?? request.slice(0, 100), top_k: 5 } });
      case "get_page_blocks":
        return reply({ tool, arguments: { page_id: args[0] } });
      case "append_to_page":
        return reply({
          tool,
          arguments: {
            page_id: args[0],
            content_markdown: args[1] ?? "",
            summary: `Append "${(args[1] ?? "").split("\n")[0]}" to the page`,
          },
        });
      case "rename_page":
        return reply({ tool, arguments: { page_id: args[0], title: args[1] } });
      case "prepare_page_changes": {
        const block = observedBlocks(user).find((b) => b.text.includes(args[1] ?? "\u0000"));
        return reply({
          tool,
          arguments: {
            page_id: args[0],
            summary: `Change "${args[1]}" to "${args[2]}"`,
            operations: block
              ? [
                  {
                    op: "update_block",
                    block_id: block.block_id,
                    expected_fingerprint: block.fingerprint ?? "unknown-fingerprint",
                    block: { text: (block.text ?? "").replace(args[1] ?? "", args[2] ?? "") },
                  },
                ]
              : [],
          },
        });
      }
      default:
        return reply({ tool, arguments: {}, reason: "mock" });
    }
  }

  // Summarizer: cite only evidence labels that were supplied.
  const refs = [...user.matchAll(/\[(S\d+)\] page:/g)].map((m) => m[1] as string);
  const proposals = (user.match(/^- [0-9a-f-]{36}:/gm) ?? []).length;
  const parts = [
    refs.length > 0
      ? `I found related notes in the workspace [${refs[0]}].`
      : "I found no supporting workspace evidence.",
    proposals > 0
      ? `I prepared ${proposals} ${proposals === 1 ? "change" : "changes"} for your approval.`
      : "I did not change anything.",
  ];
  return reply({ text: parts.join(" "), citations: refs.slice(0, 1) });
}

function json(res: ServerResponse, status: number, body: unknown): void {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

async function readBody(req: IncomingMessage): Promise<string> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    size += (chunk as Buffer).length;
    if (size > MAX_BODY_BYTES) throw new Error("body too large");
    chunks.push(chunk as Buffer);
  }
  return Buffer.concat(chunks).toString("utf8");
}

function pieces(text: string): string[] {
  return text.match(/\S+\s*|\s+/g) ?? [text];
}

const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

export async function startMockLlmServer(
  options: MockLlmOptions,
): Promise<{ server: Server; stats: MockLlmStats; close: () => Promise<void> }> {
  const stats: MockLlmStats = { requests: 0, streamed: 0, aborted: 0 };
  const id = "chatcmpl-mock";

  async function completions(req: IncomingMessage, res: ServerResponse): Promise<void> {
    let payload: {
      messages?: ChatMessage[];
      stream?: boolean;
      model?: string;
      stream_options?: { include_usage?: boolean };
    };
    try {
      payload = JSON.parse(await readBody(req)) as typeof payload;
    } catch {
      json(res, 400, { error: { message: "invalid json" } });
      return;
    }
    stats.requests += 1;
    const messages = payload.messages ?? [];
    const agent = isTitleRequest(messages)
      ? { text: buildTitle(messages), slow: false }
      : isMultiAgentRequest(messages)
        ? buildMultiAgentReply(messages)
        : isAgentRequest(messages)
          ? buildAgentReply(messages)
          : null;
    if (agent?.slow) await sleep(1500);
    const { text, slow, error } = agent
      ? { text: agent.text, slow: false, error: false }
      : buildAnswer(messages);
    const model = payload.model ?? "mock-model";
    if (error) {
      json(res, 500, { error: { message: "mock failure" } });
      return;
    }
    if (!payload.stream) {
      json(res, 200, {
        id,
        object: "chat.completion",
        model,
        choices: [
          { index: 0, message: { role: "assistant", content: text }, finish_reason: "stop" },
        ],
        usage: {
          prompt_tokens: Math.ceil(messages.map((m) => m.content).join("").length / 4),
          completion_tokens: pieces(text).length,
        },
      });
      return;
    }
    stats.streamed += 1;
    res.writeHead(200, {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache",
      Connection: "keep-alive",
    });
    let closed = false;
    res.on("close", () => {
      if (!res.writableEnded) {
        closed = true;
        stats.aborted += 1;
      }
    });
    const send = (delta: Record<string, string>, finish: string | null): void => {
      const chunk = {
        id,
        object: "chat.completion.chunk",
        model,
        choices: [{ index: 0, delta, finish_reason: finish }],
      };
      res.write(`data: ${JSON.stringify(chunk)}\n\n`);
    };
    send({ role: "assistant" }, null);
    for (const piece of pieces(text)) {
      if (closed) return;
      send({ content: piece }, null);
      await sleep(slow ? 400 : options.chunkDelayMs);
    }
    send({}, "stop");
    if (payload.stream_options?.include_usage) {
      const usage = {
        prompt_tokens: Math.ceil(messages.map((m) => m.content).join("").length / 4),
        completion_tokens: pieces(text).length,
      };
      const last = { id, object: "chat.completion.chunk", model, choices: [], usage };
      res.write(`data: ${JSON.stringify(last)}\n\n`);
    }
    res.write("data: [DONE]\n\n");
    res.end();
  }

  const server = createServer((req, res) => {
    const url = new URL(req.url ?? "/", "http://localhost");
    if (req.method === "GET" && url.pathname === "/health") {
      json(res, 200, { status: "ok" });
    } else if (req.method === "GET" && url.pathname === "/__mock/stats") {
      json(res, 200, stats);
    } else if (req.method === "POST" && url.pathname === "/v1/chat/completions") {
      completions(req, res).catch(() => {
        if (!res.headersSent) json(res, 500, { error: { message: "mock failure" } });
        else res.end();
      });
    } else {
      json(res, 404, { error: { message: "not found" } });
    }
  });
  await new Promise<void>((resolve) => server.listen(options.port, "127.0.0.1", resolve));
  return {
    server,
    stats,
    close: () =>
      new Promise<void>((resolve) => {
        server.closeAllConnections();
        server.close(() => resolve());
      }),
  };
}

const isMain =
  process.argv[1] !== undefined && import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) {
  const port = Number(process.env.MOCK_LLM_PORT ?? 54330);
  await startMockLlmServer({
    port,
    chunkDelayMs: Number(process.env.MOCK_LLM_CHUNK_DELAY_MS ?? 15),
  });
  console.log(`[mock-llm] SIMULATED OpenAI-compatible LLM on :${port} (no model)`);
}
