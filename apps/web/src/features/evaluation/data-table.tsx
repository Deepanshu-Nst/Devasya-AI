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
    <div className="overflow-x-auto rounded-lg border">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-surface-muted text-muted-foreground text-xs">
          <tr>
            {columns.map((c, i) => (
              <th
                key={c.header}
                scope="col"
                className={cn(
                  "px-3 py-2 font-medium whitespace-nowrap",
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
            <tr key={rowKey(row, index)} className="border-t">
              {columns.map((c, i) =>
                i === 0 ? (
                  <th key={c.header} scope="row" className="px-3 py-2 font-medium">
                    {c.cell(row)}
                  </th>
                ) : (
                  <td
                    key={c.header}
                    className={cn("px-3 py-2 tabular-nums", c.align !== "left" && "text-right")}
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
    <section className="flex flex-col gap-2">
      <div>
        <h3 className="font-medium">{title}</h3>
        {description ? <p className="text-muted-foreground text-xs">{description}</p> : null}
      </div>
      {children}
    </section>
  );
}
