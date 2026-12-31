// Intent recognition for the live 10-question evaluation: the real chat router must send
// every dataset question to its expected route. The Python runner executes expected_route,
// so this test is the evidence that the product would have chosen that route.
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { formatForText } from "../inbox/capture";
import { routeMessage } from "./route-message";

interface LiveQuestion {
  id: string;
  text: string;
  expected_route: "ask" | "capture" | "task";
  capture_content?: string;
  capture_format?: "text" | "markdown";
}

const DATASET = join(process.cwd(), "../../docs/evaluation/datasets/devaysa_live_10q.json");
const dataset = JSON.parse(readFileSync(DATASET, "utf8")) as { questions: LiveQuestion[] };

describe("live 10q dataset: routeMessage intent", () => {
  it("has the ten questions Q1..Q10", () => {
    expect(dataset.questions.map((q) => q.id)).toEqual(
      Array.from({ length: 10 }, (_, i) => `Q${i + 1}`),
    );
  });

  it.each(dataset.questions)("$id routes to $expected_route", (q) => {
    expect(routeMessage(q.text, { lastAnswer: null }).kind).toBe(q.expected_route);
  });

  it("extracts exactly the capture content the runner saves", () => {
    for (const q of dataset.questions.filter((item) => item.expected_route === "capture")) {
      const routed = routeMessage(q.text, { lastAnswer: null });
      expect(routed).toEqual({ kind: "capture", content: q.capture_content, useLastAnswer: false });
      expect(formatForText(q.capture_content ?? "")).toBe(q.capture_format);
    }
  });

  it("sends the task text unchanged when there is no previous answer", () => {
    for (const q of dataset.questions.filter((item) => item.expected_route === "task")) {
      expect(routeMessage(q.text, { lastAnswer: null })).toEqual({ kind: "task", request: q.text });
    }
  });
});
