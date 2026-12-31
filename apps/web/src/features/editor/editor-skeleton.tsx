import type { JSX } from "react";
import styles from "./editor.module.css";

const WIDTHS = ["60%", "100%", "92%", "78%"];

export function EditorSkeleton(): JSX.Element {
  return (
    <div className={styles.skeleton} aria-busy="true" aria-label="Loading page">
      {WIDTHS.map((width) => (
        <div key={width} className={styles.skeletonLine} style={{ width }} />
      ))}
    </div>
  );
}
