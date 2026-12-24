import { type ReactNode, useEffect, useRef, useState } from "react";

interface Props {
  label: ReactNode;
  name?: string;
  className?: string;
  left?: boolean;
  up?: boolean;
  children: ReactNode;
}

/** A button that opens a short list. Closes on a choice, on Escape and on a click elsewhere. */
export function Menu({ label, name, className = "btn plain small", left, up, children }: Props) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  const keys = (e: React.KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") {
      setOpen(false);
      button.current?.focus();
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const all = [...(box.current?.querySelectorAll<HTMLElement>(".list button, .list a") ?? [])];
      const at = all.indexOf(document.activeElement as HTMLElement);
      all[(at + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus();
    }
  };
  return (
    <div className={`menu${left ? " left" : ""}${up ? " up" : ""}`} ref={box} onKeyDown={keys}>
      <button
        ref={button}
        type="button"
        className={className}
        aria-label={name}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {label}
      </button>
      {open && (
        <div className="list" onClick={(e) => (e.target as HTMLElement).closest("button, a") && setOpen(false)}>
          {children}
        </div>
      )}
    </div>
  );
}
