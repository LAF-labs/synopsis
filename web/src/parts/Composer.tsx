import type { FormEvent } from "react";
import { Icon } from "./Icon";

/** The box a question or a memo is written in. Enter sends it. */
export function Composer({ name, action, value, set, onSend, busy, main, least = 2, most = 500 }: {
  name: string;
  action: string;
  value: string;
  set: (value: string) => void;
  onSend: (e: FormEvent) => void;
  busy?: boolean;
  main?: boolean; // the one thing this page is for
  least?: number; // letters
  most?: number;
}) {
  return (
    <form onSubmit={onSend}>
      <textarea
        aria-label={name}
        placeholder={name}
        rows={1}
        autoFocus={main}
        maxLength={most}
        value={value}
        onChange={(e) => set(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
          e.preventDefault();
          if (!busy) onSend(e);
        }}
      />
      <button className={main ? "btn icon main-action" : "btn icon"} aria-label={action} disabled={busy || value.trim().length < least}>
        <Icon name="send" />
      </button>
    </form>
  );
}
