"use client";

import { useId } from "react";

import { cn } from "@devasya/ui/lib/utils";

import type { Workflow } from "@/lib/api/agents-schemas";

import { usePageChildren } from "../pages/use-pages";
import { WORKFLOW_OPTIONS } from "./workflows";

/** Radio group of the workflows. Native radios keep arrow-key navigation and labels. */
export function WorkflowPicker({
  value,
  onChange,
  disabled,
}: {
  value: Workflow;
  onChange: (value: Workflow) => void;
  disabled?: boolean;
}) {
  const name = useId();
  return (
    <fieldset className="flex flex-col gap-1.5" disabled={disabled}>
      <legend className="mb-1 text-sm font-medium">Workflow</legend>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3" data-testid="workflow-picker">
        {WORKFLOW_OPTIONS.map((option) => {
          const checked = option.value === value;
          return (
            <label
              key={option.value}
              className={cn(
                "focus-within:ring-ring flex cursor-pointer gap-2 rounded-md border p-2 text-sm focus-within:ring-2",
                checked ? "border-accent bg-accent-subtle" : "hover:bg-muted",
              )}
            >
              <input
                type="radio"
                name={name}
                value={option.value}
                checked={checked}
                onChange={() => onChange(option.value)}
                className="accent-accent mt-0.5"
                data-testid={`workflow-${option.value}`}
              />
              <span className="flex flex-col">
                <span className="font-medium">{option.label}</span>
                <span className="text-muted-foreground text-xs">{option.description}</span>
              </span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

/** Page picker for the maintenance workflow: the workspace's top-level pages. */
export function PagePicker({
  value,
  onChange,
  required,
}: {
  value: string | null;
  onChange: (pageId: string | null) => void;
  required: boolean;
}) {
  const id = useId();
  const pages = usePageChildren(null);
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        Page to process{required ? "" : " (optional)"}
      </label>
      {pages.isPending ? (
        <p className="text-muted-foreground text-xs" role="status">
          Loading pages…
        </p>
      ) : pages.isError ? (
        <p role="alert" className="text-destructive text-xs">
          Could not load your pages.{" "}
          <button type="button" className="underline" onClick={() => void pages.refetch()}>
            Retry
          </button>
        </p>
      ) : pages.data.length === 0 ? (
        <p className="text-muted-foreground text-xs">This workspace has no pages yet.</p>
      ) : (
        <select
          id={id}
          value={value ?? ""}
          required={required}
          onChange={(event) => onChange(event.target.value || null)}
          className="bg-surface-muted focus-visible:ring-ring h-9 rounded-md border px-2 text-sm outline-none focus-visible:ring-2"
          data-testid="workflow-page"
        >
          <option value="">Choose a page…</option>
          {pages.data.map((page) => (
            <option key={page.id} value={page.id}>
              {page.title || "Untitled"}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}
