/**
 * Interop client: the OFFICIAL TypeScript MCP SDK talking to the Devasya MCP server.
 *
 * Used by apps/api/tests/integration/test_mcp_typescript_interop.py. Prints one JSON report on
 * stdout and always exits 0 when it could produce a report (failures are data in the report).
 *
 *   node --experimental-strip-types e2e/support/mcp-client.ts \
 *     --url http://127.0.0.1:8123/mcp --token dvs_mcp_... \
 *     --call 'search_demo={"query":"x"}' --call 'propose_note={"title":"t"}'
 *
 * The token is read from --token or MCP_TOKEN. It is never printed.
 */
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";

interface Args {
  url: string;
  token: string | undefined;
  calls: { name: string; arguments: Record<string, unknown> }[];
}

function parseArgs(argv: string[]): Args {
  const args: Args = { url: "", token: process.env.MCP_TOKEN, calls: [] };
  for (let i = 0; i < argv.length; i += 1) {
    const flag = argv[i];
    const value = argv[i + 1];
    if (flag === "--url" && value) {
      args.url = value;
      i += 1;
    } else if (flag === "--token" && value) {
      args.token = value;
      i += 1;
    } else if (flag === "--call" && value) {
      const eq = value.indexOf("=");
      const name = eq === -1 ? value : value.slice(0, eq);
      const raw = eq === -1 ? "{}" : value.slice(eq + 1);
      args.calls.push({ name, arguments: JSON.parse(raw) as Record<string, unknown> });
      i += 1;
    }
  }
  if (!args.url) throw new Error("--url is required");
  return args;
}

function errorInfo(error: unknown): { name: string; message: string; code?: number } {
  if (error instanceof Error) {
    const code = (error as { code?: unknown }).code;
    return {
      name: error.name,
      message: error.message.slice(0, 300),
      ...(typeof code === "number" ? { code } : {}),
    };
  }
  return { name: "Unknown", message: String(error).slice(0, 300) };
}

async function main(): Promise<void> {
  const args = parseArgs(process.argv.slice(2));
  const headers: Record<string, string> = {};
  if (args.token) headers.Authorization = `Bearer ${args.token}`;

  const transport = new StreamableHTTPClientTransport(new URL(args.url), {
    requestInit: { headers },
  });
  const client = new Client({ name: "devasya-ts-interop", version: "1.0.0" });
  const report: Record<string, unknown> = { connected: false };
  try {
    await client.connect(transport);
    report.connected = true;
    report.protocolVersion = transport.protocolVersion ?? null;
    report.serverInfo = client.getServerVersion() ?? null;
    const listed = await client.listTools();
    report.tools = listed.tools.map((tool) => tool.name);
    report.toolAnnotations = Object.fromEntries(
      listed.tools.map((tool) => [tool.name, tool.annotations?.readOnlyHint ?? null]),
    );
    const calls: unknown[] = [];
    for (const call of args.calls) {
      try {
        const result = await client.callTool({ name: call.name, arguments: call.arguments });
        calls.push({
          name: call.name,
          isError: result.isError === true,
          structuredContent: result.structuredContent ?? null,
          text: (result.content as { type: string; text?: string }[])
            .filter((block) => block.type === "text")
            .map((block) => block.text ?? "")
            .join("\n")
            .slice(0, 2000),
        });
      } catch (error) {
        calls.push({ name: call.name, protocolError: errorInfo(error) });
      }
    }
    report.calls = calls;
  } catch (error) {
    report.error = errorInfo(error);
  } finally {
    await client.close().catch(() => undefined);
  }
  process.stdout.write(`${JSON.stringify(report)}\n`);
}

main().catch((error: unknown) => {
  process.stderr.write(`${errorInfo(error).message}\n`);
  process.exit(1);
});
