import type { ReactNode } from "react";

import { cn } from "@devasya/ui/lib/utils";

export interface Column<T> {
  header: string;
  align?: "left" | "right";
  cell: (row: T) => ReactNode;
}

/** A compact accessible table. The first column is the row header. */
export function DataTable<T>({
  caption,
  columns,
  rows,
  rowKey,
}: {
  caption: string;
  columns: Column<T>[];
  rows: readonly T[];
  rowKey: (row: T, index: number) => string;
}) {
  return (
    <div className="bg-surface overflow-x-auto rounded-xl border shadow-xs">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-surface-muted text-muted-foreground text-xs">
          <tr>
            {columns.map((c, i) => (
              <th
                key={c.header}
                scope="col"
                className={cn(
                  "px-4 py-2.5 font-medium whitespace-nowrap",
                  i > 0 && c.align !== "left" && "text-right",
                )}
              >
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr
              key={rowKey(row, index)}
              className="hover:bg-surface-muted/60 border-t transition-colors"
            >
              {columns.map((c, i) =>
                i === 0 ? (
                  <th key={c.header} scope="row" className="px-4 py-2.5 font-medium">
                    {c.cell(row)}
                  </th>
                ) : (
                  <td
                    key={c.header}
                    className={cn("px-4 py-2.5 tabular-nums", c.align !== "left" && "text-right")}
                  >
                    {c.cell(row)}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Section({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <h3 className="text-[0.9375rem] font-semibold tracking-tight">{title}</h3>
        {description ? (
          <p className="text-muted-foreground max-w-prose text-xs leading-relaxed">{description}</p>
        ) : null}
      </div>
      {children}
    </section>
  );
}
