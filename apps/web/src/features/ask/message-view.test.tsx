import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AgentRun, AgentRunDetail } from "@/lib/api/agents-schemas";
import type { Citation, Message } from "@/lib/api/ask-schemas";
import type { ChangesetDetail } from "@/lib/api/changesets-schemas";

const runs = vi.hoisted(() => ({
  query: {} as Record<string, unknown>,
}));
const changes = vi.hoisted(() => ({
  query: {} as Record<string, unknown>,
  mutate: vi.fn(),
  decide: { isPending: false, variables: undefined as unknown },
}));

const workspace = vi.hoisted(() => ({ role: "editor" as "owner" | "editor" | "viewer" }));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u", workspaceId: "w", role: workspace.role }),
  canEditRole: (role: string) => role !== "viewer",
}));
vi.mock("../delegate/use-delegate", () => ({
  useRunLive: () => ({ query: runs.query, events: [], connection: "idle", resume: vi.fn() }),
}));
vi.mock("../changesets/use-changesets", () => ({
  useChangeset: () => changes.query,
  useDecideChangeset: () => ({ ...changes.decide, mutate: changes.mutate }),
  useRefreshChangesetsOn: () => undefined,
}));

import {
  answerForClipboard,
  AssistantMessage,
  GENERAL_ANSWER_LABEL,
  StreamingAnswer,
} from "./message-view";
import { cleanTaskRequest, decidedChangesText, shortTaskTitle, taskStatusText } from "./task-card";

const ID = "11111111-1111-4111-8111-111111111111";
const PAGE = "22222222-2222-4222-8222-222222222222";
const RUN = "33333333-3333-4333-8333-333333333333";
const CS = "44444444-4444-4444-8444-444444444444";

function message(patch: Partial<Message> = {}): Message {
  return {
    id: ID,
    role: "assistant",
    content: "Reinforcement learning trains agents with rewards.",
    status: "completed",
    error_code: null,
    created_at: "2025-01-01T00:00:00Z",
    completed_at: "2025-01-01T00:00:01Z",
    citations: [],
    metadata: {},
    ...patch,
  };
}

const citation: Citation = {
  ref: "S1",
  ordinal: 1,
  page_id: PAGE,
  block_id: null,
  source_block_id: null,
  source_revision: 1,
  page_title: "Atlas",
  heading_path: ["Launch"],
  excerpt: "Launch is March 14.",
  route: `/pages/${PAGE}`,
  available: true,
};

function run(patch: Partial<AgentRun> = {}): AgentRun {
  return {
    id: RUN,
    workspace_id: ID,
    workflow: "delegate",
    context: {},
    conversation_id: ID,
    source: "web",
    request: "Update the Atlas page",
    status: "running",
    current_step: null,
    plan: [],
    summary: null,
    result: { citations: [], changeset_ids: [], answer: null, outcome: null, steps: null },
    usage: {
      steps: 0,
      tool_calls: 0,
      llm_calls: 0,
      prompt_tokens: 0,
      completion_tokens: 0,
      external_calls: 0,
    },
    limits: {},
    error_code: null,
    created_at: "2025-01-01T00:00:00Z",
    updated_at: "2025-01-01T00:00:00Z",
    started_at: null,
    completed_at: null,
    ...patch,
  };
}

function detailOf(r: AgentRun, withChange = false): AgentRunDetail {
  return {
    run: r,
    events: [],
    tool_calls: [],
    subtasks: [],
    changesets: withChange
      ? [
          {
            id: CS,
            workspace_id: ID,
            page_id: PAGE,
            page_title: "Atlas",
            agent_run_id: RUN,
            origin: "agent",
            operation_type: "edit_page",
            status: "awaiting_approval",
            summary: "Add launch date",
            error_code: null,
            reverts_changeset_id: null,
            reverted_by_changeset_id: null,
            created_at: "2025-01-01T00:00:00Z",
            approved_at: null,
            applied_at: null,
            reverted_at: null,
          },
        ]
      : [],
  };
}

function changeset(patch: Partial<ChangesetDetail> = {}): ChangesetDetail {
  return {
    id: CS,
    workspace_id: ID,
    page_id: PAGE,
    page_title: "Atlas",
    agent_run_id: RUN,
    origin: "agent",
    operation_type: "edit_page",
    status: "awaiting_approval",
    summary: "Add launch date",
    error_code: null,
    reverts_changeset_id: null,
    reverted_by_changeset_id: null,
    created_at: "2025-01-01T00:00:00Z",
    approved_at: null,
    applied_at: null,
    reverted_at: null,
    source_revision: 1,
    resulting_revision: null,
    operations: [],
    preview: {
      page_title: "Atlas",
      title_change: null,
      move: null,
      diff: [
        {
          kind: "added",
          before: null,
          after: {
            block_id: "b1",
            type: "paragraph",
            text: "Launch is March 14.",
            depth: 0,
            props: {},
          },
        },
      ],
      diff_truncated: false,
    },
    conflict: null,
    events: [],
    ...patch,
  } as ChangesetDetail;
}

function taskMessage(): Message {
  return message({
    content: "Started a task. Any change it proposes waits for your review.",
    metadata: {
      kind: "action",
      action: { type: "task", run_id: RUN, title: "Update the Atlas page" },
    },
  });
}

beforeEach(() => {
  changes.mutate.mockReset();
  changes.decide = { isPending: false, variables: undefined };
  runs.query = { isPending: false, isError: false, data: detailOf(run()) };
  changes.query = { isPending: false, isError: false, data: changeset() };
});

describe("answer modes", () => {
  it("labels a general answer and shows no sources, confidence or abstention box", () => {
    render(
      <AssistantMessage
        message={message({
          metadata: { answer_mode: "general", insufficient_evidence: true, confidence: "none" },
        })}
        conversationId={ID}
      />,
    );
    expect(
      screen.getByText("Reinforcement learning trains agents with rewards."),
    ).toBeInTheDocument();
    expect(screen.getByTestId("general-answer-label")).toHaveTextContent(GENERAL_ANSWER_LABEL);
    expect(screen.queryByTestId("insufficient-evidence")).toBeNull();
    expect(screen.queryByTestId("confidence")).toBeNull();
    expect(screen.queryByTestId("answer-sources")).toBeNull();
  });

  it("shows 'From your pages' sources for a workspace answer, without a confidence badge", () => {
    render(
      <AssistantMessage
        message={message({
          content: "Atlas launches on March 14 [S1].",
          citations: [citation],
          metadata: { answer_mode: "workspace", confidence: "high" },
        })}
        conversationId={ID}
      />,
    );
    const row = screen.getByTestId("answer-sources");
    expect(row).toHaveTextContent("From your pages");
    expect(screen.getByRole("link", { name: "Atlas" })).toHaveAttribute(
      "href",
      `/pages/${PAGE}?conversation=${ID}`,
    );
    expect(screen.getByTestId("citation-chip")).toBeInTheDocument();
    expect(screen.queryByTestId("confidence")).toBeNull();
    expect(screen.queryByTestId("general-answer-label")).toBeNull();
  });

  it("keeps the old display for answers without a mode", () => {
    render(
      <AssistantMessage
        message={message({ citations: [citation], metadata: { confidence: "high" } })}
        conversationId={null}
      />,
    );
    expect(screen.getByTestId("confidence")).toHaveTextContent("Confidence: High");
    expect(screen.getByRole("region", { name: "Sources" })).toBeInTheDocument();
    expect(screen.queryByTestId("answer-sources")).toBeNull();
  });

  it("uses plain stage labels while streaming", () => {
    const { rerender } = render(<StreamingAnswer stage={null} text="" />);
    expect(screen.getByTestId("ask-stage")).toHaveTextContent("Thinking…");
    rerender(<StreamingAnswer stage="retrieving" text="" />);
    expect(screen.getByTestId("ask-stage")).toHaveTextContent("Looking through your pages…");
    rerender(<StreamingAnswer stage="generating" text="Hel" />);
    expect(screen.getByTestId("ask-stage")).toHaveTextContent("Writing…");
  });
});

describe("action messages", () => {
  it("shows a saved page with a link", () => {
    render(
      <AssistantMessage
        message={message({
          content: "Saved as a page: Launch notes.",
          metadata: {
            kind: "action",
            action: { type: "capture", page_id: PAGE, title: "Launch notes" },
          },
        })}
        conversationId={ID}
      />,
    );
    expect(screen.getByTestId("action-capture")).toHaveTextContent("Saved as a page: Launch notes");
    expect(screen.getByRole("link", { name: "Open page" })).toHaveAttribute(
      "href",
      `/pages/${PAGE}`,
    );
    expect(screen.queryByTestId("assistant-message")).toBeNull();
  });

  it("shows a working task with a details link", () => {
    render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
    const card = screen.getByTestId("task-card");
    expect(card).toHaveTextContent("Update the Atlas page");
    expect(screen.getByTestId("task-status")).toHaveTextContent("Working on it…");
    expect(screen.getByTestId("task-details")).toHaveAttribute("href", `/delegate/runs/${RUN}`);
    expect(card.textContent).not.toMatch(/agent|workflow|delegate/i);
    expect(screen.queryByTestId("task-read-only")).toBeNull();
  });

  it("tells a viewer that their task is read-only", () => {
    workspace.role = "viewer";
    try {
      render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
      expect(screen.getByTestId("task-read-only")).toHaveTextContent("won't propose changes");
    } finally {
      workspace.role = "editor";
    }
  });

  it("shows the proposed change inline with Approve and Reject", async () => {
    runs.query = {
      isPending: false,
      isError: false,
      data: detailOf(run({ status: "waiting_approval" }), true),
    };
    render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
    expect(screen.getByTestId("task-status")).toHaveTextContent("Waiting for your review");
    expect(screen.getByTestId("diff-view")).toHaveTextContent("Launch is March 14.");
    await userEvent.click(screen.getByTestId("task-approve"));
    expect(changes.mutate).toHaveBeenCalledWith("approve", expect.anything());
    await userEvent.click(screen.getByTestId("task-reject"));
    expect(changes.mutate).toHaveBeenCalledWith("reject", expect.anything());
  });

  it("asks for confirmation before applying a change that removes content", async () => {
    runs.query = {
      isPending: false,
      isError: false,
      data: detailOf(run({ status: "waiting_approval" }), true),
    };
    changes.query = {
      isPending: false,
      isError: false,
      data: changeset({
        preview: {
          page_title: "Atlas",
          title_change: null,
          move: null,
          diff: [
            {
              kind: "removed",
              before: { block_id: "b1", type: "paragraph", text: "Old", depth: 0, props: {} },
              after: null,
            },
          ],
          diff_truncated: false,
        },
      }),
    };
    render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
    await userEvent.click(screen.getByTestId("task-approve"));
    expect(changes.mutate).not.toHaveBeenCalled();
    await userEvent.click(screen.getByTestId("task-approve-confirm"));
    expect(changes.mutate).toHaveBeenCalledWith("approve", expect.anything());
  });

  it("after applying offers Undo and Open page", async () => {
    runs.query = {
      isPending: false,
      isError: false,
      data: detailOf(run({ status: "completed" }), true),
    };
    changes.query = { isPending: false, isError: false, data: changeset({ status: "applied" }) };
    render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
    expect(screen.getByTestId("task-applied")).toHaveTextContent("Applied");
    expect(screen.queryByTestId("task-approve")).toBeNull();
    expect(screen.getByTestId("task-open-page")).toHaveAttribute("href", `/pages/${PAGE}`);
    await userEvent.click(screen.getByTestId("task-undo"));
    expect(changes.mutate).toHaveBeenCalledWith("undo", expect.anything());
  });

  it("says when an undo restored the page", () => {
    runs.query = {
      isPending: false,
      isError: false,
      data: detailOf(run({ status: "completed" }), true),
    };
    changes.query = { isPending: false, isError: false, data: changeset({ status: "reverted" }) };
    render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
    expect(screen.getByTestId("task-change-outcome")).toHaveTextContent("Undone");
    expect(screen.queryByTestId("task-undo")).toBeNull();
  });

  it("titles the card 'Task' with a short request, without directive syntax", () => {
    const long =
      "Update the Decisions mya2gku71cvy7 page with a follow-up about the venue and the catering. " +
      "[[agent:append 2b71a452-3118-431c-8c1d-8302839d096f | - [ ] Confirm the venue]]";
    render(
      <AssistantMessage
        message={message({
          content: "Started a task.",
          metadata: { kind: "action", action: { type: "task", run_id: RUN, title: long } },
        })}
        conversationId={ID}
      />,
    );
    const heading = screen.getByTestId("task-title");
    expect(heading).toHaveTextContent(/^Task/);
    expect(heading.textContent).not.toMatch(/\[\[|agent:|2b71a452/);
    expect(heading.textContent).toMatch(/…$/);
    // The full request (cleaned) stays available on hover and to assistive tech.
    expect(heading).toHaveAttribute("title", cleanTaskRequest(long));
    expect(screen.getByTestId("task-card")).toHaveAccessibleName(`Task: ${cleanTaskRequest(long)}`);
  });

  it("states the current outcome once every change is decided", () => {
    const detail = detailOf(run({ status: "completed" }), true);
    detail.changesets[0]!.status = "reverted";
    runs.query = { isPending: false, isError: false, data: detail };
    changes.query = { isPending: false, isError: false, data: changeset({ status: "reverted" }) };
    render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
    expect(screen.getByTestId("task-status")).toHaveTextContent("Done");
    expect(screen.getByTestId("task-decided")).toHaveTextContent("Change undone");
  });

  it("does not state an outcome while a change waits for review", () => {
    runs.query = {
      isPending: false,
      isError: false,
      data: detailOf(run({ status: "waiting_approval" }), true),
    };
    render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
    expect(screen.queryByTestId("task-decided")).toBeNull();
  });

  it("shows a finished task's result", () => {
    runs.query = {
      isPending: false,
      isError: false,
      data: detailOf(
        run({
          status: "completed",
          summary: "Compared three vendors.\n\nSteps: 2 done, 0 failed, 0 not run.",
          result: {
            citations: [],
            changeset_ids: [],
            answer: "Compared three vendors.",
            outcome: null,
            steps: null,
          },
        }),
      ),
    };
    render(<AssistantMessage message={taskMessage()} conversationId={ID} />);
    expect(screen.getByTestId("task-status")).toHaveTextContent("Done");
    // The plain answer, without the step counts and ids meant for the Details page.
    expect(screen.getByTestId("task-result")).toHaveTextContent("Compared three vendors.");
    expect(screen.getByTestId("task-result")).not.toHaveTextContent("Steps:");
  });
});

describe("taskStatusText", () => {
  it("uses plain words for every state", () => {
    expect(taskStatusText(run({ status: "queued" }))).toBe("Working on it…");
    expect(taskStatusText(run({ status: "planning" }))).toBe("Working on it…");
    expect(taskStatusText(run({ status: "cancelled" }))).toBe("Stopped");
    expect(taskStatusText(run({ status: "failed", error_code: "timeout" }))).toBe(
      "Couldn't finish: it took too long.",
    );
    expect(taskStatusText(run({ status: "failed", error_code: "weird" }))).toBe(
      "Couldn't finish: something went wrong.",
    );
    expect(
      taskStatusText(
        run({
          status: "completed",
          result: {
            citations: [],
            changeset_ids: [],
            answer: null,
            outcome: "partial",
            steps: null,
          },
        }),
      ),
    ).toBe("Done, but some steps didn't work");
  });
});

describe("task card helpers", () => {
  it("strips directives and clips at a word boundary", () => {
    expect(cleanTaskRequest("Update  the page [[agent:append x | y]] now")).toBe(
      "Update the page now",
    );
    expect(shortTaskTitle("Short request")).toBe("Short request");
    expect(shortTaskTitle("[[agent:append x | y]]")).toBe("");
    const clipped = shortTaskTitle("alpha beta gamma delta epsilon", 20);
    expect(clipped).toBe("alpha beta gamma…");
  });

  it("summarises decided changes", () => {
    const base = detailOf(run(), true).changesets[0]!;
    const cs = (status: typeof base.status, patch = {}) => ({ ...base, status, ...patch });
    expect(decidedChangesText([])).toBeNull();
    expect(decidedChangesText([cs("awaiting_approval")])).toBeNull();
    expect(decidedChangesText([cs("applied"), cs("awaiting_approval")])).toBeNull();
    expect(decidedChangesText([cs("applied")])).toBe("Change applied");
    expect(decidedChangesText([cs("rejected")])).toBe("Change rejected");
    expect(decidedChangesText([cs("reverted"), cs("applied", { reverts_changeset_id: CS })])).toBe(
      "Change undone",
    );
    expect(decidedChangesText([cs("applied"), cs("applied")])).toBe("All 2 changes applied");
    expect(decidedChangesText([cs("applied"), cs("rejected")])).toBe("All changes reviewed");
  });
});

describe("answer actions", () => {
  it("copies a finished answer without source markers", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    render(
      <AssistantMessage
        message={message({
          content: "Rewards shape behaviour [S1]. Agents learn by trial [S1, S2].",
          metadata: { answer_mode: "general" },
        })}
        conversationId={ID}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Copy answer" }));
    expect(writeText).toHaveBeenCalledWith("Rewards shape behaviour. Agents learn by trial.");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("offers no copy action for an unfinished answer or a stream", () => {
    const { unmount } = render(
      <AssistantMessage message={message({ status: "cancelled" })} conversationId={ID} />,
    );
    expect(screen.queryByTestId("answer-copy")).not.toBeInTheDocument();
    unmount();
    render(<StreamingAnswer stage="generating" text="Partial" />);
    expect(screen.queryByTestId("answer-copy")).not.toBeInTheDocument();
  });

  it("strips every marker form", () => {
    expect(answerForClipboard("A [S1]; b [ S2 ; S10 ].")).toBe("A; b.");
  });
});
