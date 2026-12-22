import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("../pages/use-pages", () => ({
  usePageChildren: () => ({ isPending: false, isError: false, data: [] }),
}));

import { TaskComposer } from "./task-composer";

function setup(props: Partial<Parameters<typeof TaskComposer>[0]> = {}) {
  const onSubmit = vi.fn().mockResolvedValue(true);
  render(
    <TaskComposer
      workspaceName="Acme"
      pending={false}
      error={null}
      onSubmit={onSubmit}
      {...props}
    />,
  );
  return { onSubmit, box: screen.getByRole("textbox", { name: /What should the agent do/ }) };
}

describe("TaskComposer", () => {
  it("routes the task automatically and explains the choice", async () => {
    const user = userEvent.setup();
    const { onSubmit, box } = setup();
    expect(screen.queryByTestId("route-explanation")).toBeNull();
    // The workflow picker is tucked away under "Advanced".
    expect(screen.getByTestId("workflow-picker").closest("details")).not.toHaveAttribute("open");

    await user.type(box, "Research what we know about Atlas");
    expect(screen.getByTestId("route-explanation")).toHaveTextContent(
      "Devasya will search your workspace, gather evidence and write a cited report.",
    );
    await user.click(screen.getByTestId("delegate-submit"));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        request: "Research what we know about Atlas",
        workflow: "research",
      }),
    );
  });

  it("uses the single agent for a simple edit", async () => {
    const user = userEvent.setup();
    const { onSubmit, box } = setup();
    await user.type(box, "Add a follow-up list to the Roadmap page");
    expect(screen.getByTestId("route-explanation")).toHaveTextContent(
      "Devasya will plan the task, read the pages it needs and propose changes",
    );
    await user.click(screen.getByTestId("delegate-submit"));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ workflow: "delegate" }));
  });

  it("lets experts pick a workflow under Advanced and return to automatic", async () => {
    const user = userEvent.setup();
    const { onSubmit, box } = setup();
    await user.type(box, "Add a list");
    await user.click(screen.getByText("Advanced"));
    await user.click(screen.getByTestId("workflow-complex"));
    expect(screen.getByTestId("route-explanation")).toHaveTextContent(
      "You chose the Complex workflow.",
    );
    await user.click(screen.getByTestId("delegate-submit"));
    expect(onSubmit).toHaveBeenLastCalledWith(expect.objectContaining({ workflow: "complex" }));

    await user.type(box, "Add a list");
    await user.click(screen.getByRole("button", { name: "Let Devasya choose" }));
    await user.click(screen.getByTestId("delegate-submit"));
    expect(onSubmit).toHaveBeenLastCalledWith(expect.objectContaining({ workflow: "delegate" }));
  });

  it("prefills from the URL without submitting", () => {
    const { onSubmit, box } = setup({ initialTask: "Tidy the Roadmap" });
    expect(box).toHaveValue("Tidy the Roadmap");
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("shows the reason and disables submit when agents are unavailable", async () => {
    const user = userEvent.setup();
    const { box } = setup({ unavailableReason: "No language model is configured." });
    await user.type(box, "Add a list");
    expect(screen.getByTestId("delegate-submit")).toBeDisabled();
    expect(screen.getByTestId("delegate-unavailable")).toHaveTextContent(
      "No language model is configured.",
    );
  });
});
