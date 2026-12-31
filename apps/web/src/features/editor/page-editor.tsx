"use client";

import dynamic from "next/dynamic";
import type { JSX } from "react";
import { EditorSkeleton } from "./editor-skeleton";
import type { PageEditorProps } from "./types";

// BlockNote, Yjs and the provider load only in the browser, after hydration.
const PageEditorClient = dynamic(() => import("./editor-root").then((m) => m.PageEditorImpl), {
  ssr: false,
  loading: () => <EditorSkeleton />,
});

export function PageEditor(props: PageEditorProps): JSX.Element {
  return <PageEditorClient {...props} />;
}
