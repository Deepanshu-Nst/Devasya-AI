import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { askEventSchemas } from "@/lib/api/ask-schemas";
import { askGraphSchema } from "@/lib/api/graph-schemas";

import { GraphContextPanel } from "./graph-context-panel";
import { explainSource } from "./source-list";
import { IDLE, streamReducer } from "./stream-state";

const graph = askGraphSchema.parse({
  entities: [
    { id: "n1", name: "Ana", type: "person" },
    { id: "n2", name: "Apollo", type: "project" },
  ],
  facts: [
    { source: "Ana", type: "WORKS_ON", target: "Apollo", status: "confirmed", confidence: 1 },
    {
      source: { name: "Apollo" },
      type: "DEPENDS_ON",
      target: "Vega",
      status: "inferred",
      confidence: 0.55,
    },
  ],
  model_version: "graph-extractor@1.2.0",
});

describe("GraphContextPanel", () => {
  it("renders nothing without graph context", () => {
    const { container } = render(<GraphContextPanel graph={null} />);
    expect(container).toBeEmptyDOMElement();
    const empty = render(<GraphContextPanel graph={askGraphSchema.parse({})} />);
    expect(empty.container).toBeEmptyDOMElement();
  });

  it("is collapsed by default and lists entities and labelled facts", async () => {
    render(<GraphContextPanel graph={graph} />);
    const panel = screen.getByTestId("graph-context");
    expect(panel).not.toHaveAttribute("open");
    expect(panel).toHaveTextContent("Knowledge graph context");
    expect(panel).toHaveTextContent("2 entities, 2 facts");
    expect(screen.getByTestId("graph-model-version")).toHaveTextContent("graph-extractor@1.2.0");

    await userEvent.click(screen.getByText("Knowledge graph context"));
    expect(panel).toHaveAttribute("open");
    const facts = screen.getAllByTestId("graph-fact");
    expect(facts[0]).toHaveAttribute("data-fact-status", "confirmed");
    expect(within(facts[0]!).getByText("Confirmed")).toBeVisible();
    expect(facts[0]).toHaveTextContent("Ana works on Apollo");
    expect(facts[1]).toHaveAttribute("data-fact-status", "inferred");
    expect(facts[1]).toHaveTextContent("Inferred");
    expect(facts[1]).toHaveTextContent("Apollo depends on Vega");
    expect(facts[1]).toHaveTextContent("confidence 55%");
    expect(screen.getByTestId("graph-entities")).toHaveTextContent("Ana · Person");
    expect(panel).toHaveTextContent("they are not sources for the answer");
  });
});

describe("graph SSE event", () => {
  it("is parsed and kept in the stream state", () => {
    const data = askEventSchemas.graph.parse({ entities: [], facts: [] });
    const started = streamReducer(IDLE, { type: "start", question: "q", conversationId: null });
    const next = streamReducer(started, { type: "event", event: { type: "graph", data } });
    expect(next.graph).toEqual(data);
    expect(streamReducer(next, { type: "reset" }).graph).toBeNull();
  });
});

describe("explainSource", () => {
  it("explains channel, rank and score only when present", () => {
    expect(explainSource(null)).toBeNull();
    expect(explainSource({})).toBeNull();
    expect(explainSource({ channels: ["graph", "lexical"], rank: 2, score: 0.8421 })).toBe(
      "graph + lexical · rank 2 · score 0.842",
    );
    expect(explainSource({ channel: "semantic" })).toBe("semantic");
  });
});
