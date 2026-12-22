import { describe, expect, it } from "vitest";

import { parseServerMessage, validCitations } from "./protocol";

describe("parseServerMessage", () => {
  it("parses known messages", () => {
    expect(
      parseServerMessage('{"type":"turn.started","turn_id":3,"mode":"ask","utterance_id":"u1"}'),
    ).toEqual({
      type: "turn.started",
      turn_id: 3,
      mode: "ask",
      utterance_id: "u1",
    });
    expect(
      parseServerMessage('{"type":"agent.event","run_id":"r","event_type":"plan"}'),
    ).toMatchObject({
      payload: {},
    });
  });

  it("ignores unknown types, bad shapes and non-JSON", () => {
    expect(parseServerMessage('{"type":"mystery"}')).toBeNull();
    expect(parseServerMessage('{"type":"turn.done","turn_id":"x"}')).toBeNull();
    expect(parseServerMessage("not json")).toBeNull();
    expect(parseServerMessage("[]")).toBeNull();
  });
});

describe("validCitations", () => {
  it("keeps only well-formed citations", () => {
    const good = {
      ref: "S1",
      ordinal: 1,
      page_id: "11111111-1111-4111-8111-111111111111",
      block_id: null,
      source_block_id: null,
      source_revision: 1,
      page_title: "T",
      heading_path: [],
      excerpt: "e",
      route: "/pages/11111111-1111-4111-8111-111111111111",
      available: true,
    };
    expect(validCitations([good, { ref: 1 }, null])).toHaveLength(1);
  });
});
