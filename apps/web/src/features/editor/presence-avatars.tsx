import type { JSX } from "react";
import styles from "./editor.module.css";
import type { PresenceUser } from "./presence";

const MAX_VISIBLE = 5;

function initial(name: string): string {
  return (name.trim().charAt(0) || "?").toUpperCase();
}

export function PresenceAvatars({ users }: { users: PresenceUser[] }): JSX.Element {
  const visible = users.slice(0, MAX_VISIBLE);
  const extra = users.length - visible.length;
  return (
    <ul className={styles.presence} aria-label="People on this page">
      {visible.map((u) => (
        <li key={u.id} className={styles.avatar} style={{ background: u.color }} title={u.name}>
          <span aria-hidden="true">{initial(u.name)}</span>
          <span className="sr-only">{u.name}</span>
        </li>
      ))}
      {extra > 0 ? (
        <li className={styles.avatar} style={{ background: "var(--muted-foreground)" }}>
          +{extra}
        </li>
      ) : null}
    </ul>
  );
}
