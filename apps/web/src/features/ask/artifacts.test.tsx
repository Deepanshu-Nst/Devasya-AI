import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import type { Message } from "@/lib/api/ask-schemas";

import { ArtifactPane, useArtifactStore } from "./artifact-pane";
import {
  createHistory,
  currentVersion,
  detectArtifacts,
  downloadName,
  editReference,
  extensionFor,
  saveVersion,
  selectVersion,
} from "./artifacts";
import { appendToDraft, ChatSurfaceContext } from "./chat-context";
import { AssistantMessage } from "./message-view";

const ID = "11111111-1111-4111-8111-111111111111";

function code(lines: number, lang = "python"): string {
  const body = Array.from({ length: lines }, (_, i) => `x${i} = ${i}`).join("\n");
  return `\`\`\`${lang}\n${body}\n\`\`\``;
}

function longDocument(): string {
  const para = "Atlas is the new planning tool for the team. ".repeat(14);
  return `# Launch plan\n\n${para} [S1]\n\n## Timeline\n\n${para}\n\n## Risks\n\n${para}`;
}

describe("detectArtifacts", () => {
  it("finds a code block of 15 lines or more, not a shorter one", () => {
    expect(detectArtifacts(ID, `Short:\n\n${code(14)}`)).toEqual([]);
    const [artifact] = detectArtifacts(ID, `Here:\n\n${code(15)}`);
    expect(artifact).toMatchObject({
      id: `${ID}:code:0`,
      kind: "code",
      title: "Python code",
      language: "python",
      extension: "py",
    });
    expect(artifact!.content.split("\n")).toHaveLength(15);
  });

  it("finds a long structured document (2+ headings, 1,200+ characters)", () => {
    const [doc] = detectArtifacts(ID, longDocument());
    expect(doc).toMatchObject({ kind: "document", title: "Launch plan", extension: "md" });
    // Source markers mean nothing outside the answer.
    expect(doc!.content).not.toContain("[S1]");
  });

  it("ignores short documents and documents with one heading", () => {
    expect(detectArtifacts(ID, "# A\n\nshort\n\n## B\n\nshort")).toEqual([]);
    expect(detectArtifacts(ID, `# Only\n\n${"word ".repeat(400)}`)).toEqual([]);
  });

  it("maps languages to download extensions", () => {
    expect(extensionFor("TypeScript")).toBe("ts");
    expect(extensionFor("bash")).toBe("sh");
    expect(extensionFor("")).toBe("txt");
    expect(extensionFor("brainfuck")).toBe("txt");
    expect(downloadName({ title: "Launch plan: Q3!", extension: "md" })).toBe("launch-plan-q3.md");
  });
});

describe("artifact versions", () => {
  it("keeps v1 as the original and adds a version per saved edit", () => {
    let history = createHistory("one");
    history = saveVersion(history, "two");
    history = saveVersion(history, "two");
    history = saveVersion(history, "three");
    expect(history.versions.map((v) => v.number)).toEqual([1, 2, 3]);
    expect(currentVersion(history).content).toBe("three");
    history = selectVersion(history, 0);
    expect(currentVersion(history)).toEqual({ number: 1, content: "one" });
    expect(selectVersion(history, 9)).toBe(history);
  });

  it("references an edit as a quote for the composer", () => {
    const text = editReference(
      { title: "Launch plan", kind: "document", language: "markdown" },
      { number: 2, content: "Line one\n\nLine two" },
    );
    expect(text).toBe(
      'About my edited version (v2) of "Launch plan":\n\n> Line one\n>\n> Line two\n\n',
    );
    expect(appendToDraft("", "x")).toBe("x");
    expect(appendToDraft("draft ", "x")).toBe("draft\n\nx");
  });
});

function answer(content: string): Message {
  return {
    id: ID,
    role: "assistant",
    content,
    status: "completed",
    error_code: null,
    created_at: "",
    completed_at: null,
    citations: [],
    metadata: { answer_mode: "general" },
  };
}

function Harness({ content, onFill }: { content: string; onFill: (text: string) => void }) {
  const store = useArtifactStore();
  const [filled, setFilled] = useState("");
  return (
    <ChatSurfaceContext.Provider
      value={{
        fillComposer: (text) => {
          setFilled(text);
          onFill(text);
        },
        openArtifact: store.openArtifact,
        openArtifactId: store.open?.id ?? null,
      }}
    >
      <AssistantMessage message={answer(content)} conversationId={ID} />
      {store.open && store.history ? (
        <ArtifactPane
          artifact={store.open}
          history={store.history}
          onSave={store.save}
          onSelect={store.select}
          onClose={store.close}
          onAskAboutEdits={(artifact, history) =>
            store && setFilled(editReference(artifact, currentVersion(history)))
          }
        />
      ) : null}
      <output data-testid="filled">{filled}</output>
    </ChatSurfaceContext.Provider>
  );
}

describe("canvas", () => {
  it("offers no canvas for a short answer or outside the chat", () => {
    const { unmount } = render(<Harness content="Short answer." onFill={vi.fn()} />);
    expect(screen.queryByTestId("artifact-open")).toBeNull();
    unmount();
    render(<AssistantMessage message={answer(`Code:\n\n${code(20)}`)} conversationId={ID} />);
    expect(screen.queryByTestId("artifact-open")).toBeNull();
  });

  it("opens code in the canvas, saves edits as versions and switches between them", async () => {
    const user = userEvent.setup();
    render(<Harness content={`Here you go:\n\n${code(16)}`} onFill={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "Open in canvas: Python code" }));
    const pane = screen.getByTestId("artifact-pane");
    expect(within(pane).getByTestId("artifact-title")).toHaveTextContent("Python code");
    expect(within(pane).getByRole("button", { name: "Download python-code.py" })).toBeVisible();
    const editor = within(pane).getByTestId("artifact-editor");
    expect(editor).toHaveValue(code(16).split("\n").slice(1, -1).join("\n"));
    expect(within(pane).getByTestId("artifact-ask")).toBeDisabled();

    await user.clear(editor);
    await user.type(editor, "print('v2')");
    await user.click(within(pane).getByTestId("artifact-save"));
    const versions = within(pane).getByTestId("artifact-version");
    expect(
      within(versions)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["v1 · original", "v2 · edited (latest)"]);
    expect(versions).toHaveValue("1");

    await user.selectOptions(versions, "0");
    expect(within(pane).getByTestId("artifact-editor")).toHaveValue(
      code(16).split("\n").slice(1, -1).join("\n"),
    );
    await user.selectOptions(versions, "1");
    expect(within(pane).getByTestId("artifact-editor")).toHaveValue("print('v2')");

    await user.click(within(pane).getByTestId("artifact-ask"));
    expect(screen.getByTestId("filled").textContent).toBe(
      "About my edited version (v2) of \"Python code\":\n\n> ```python\n> print('v2')\n> ```\n\n",
    );

    await user.click(within(pane).getByRole("button", { name: "Close canvas" }));
    expect(screen.queryByTestId("artifact-pane")).toBeNull();
  });

  it("shows a document as a preview with an Edit toggle; asking saves the edit first", async () => {
    const user = userEvent.setup();
    render(<Harness content={longDocument()} onFill={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "Open in canvas: Launch plan" }));
    const pane = screen.getByTestId("artifact-pane");
    expect(within(pane).getByTestId("artifact-preview")).toHaveAttribute("aria-pressed", "true");
    expect(within(pane).getByTestId("artifact-preview-body")).toHaveTextContent("Timeline");
    expect(within(pane).queryByTestId("artifact-editor")).toBeNull();

    await user.click(within(pane).getByTestId("artifact-edit"));
    const editor = within(pane).getByTestId("artifact-editor");
    await user.type(editor, "{Control>}{End}{/Control} Done.");
    await user.click(within(pane).getByTestId("artifact-ask"));
    expect(within(pane).getByTestId("artifact-version")).toHaveValue("1");
    expect(screen.getByTestId("filled").textContent).toMatch(
      /^About my edited version \(v2\) of "Launch plan":\n\n> # Launch plan/,
    );
  });
});
