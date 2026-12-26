import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";

interface Props {
  label: ReactNode;
  name?: string;
  className?: string;
  children: ReactNode;
}

/** A button that opens a short list. Closes on a choice, on Escape and on a click elsewhere. */
export function Menu({ label, name, className = "btn icon", children }: Props) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  // Placed on the window, so that no panel that scrolls cuts it off
  useLayoutEffect(() => {
    if (!open || !list.current || !button.current) return;
    const from = button.current.getBoundingClientRect();
    const { offsetWidth: width, offsetHeight: height } = list.current;
    const left = from.left + width > innerWidth - 8 ? from.right - width : from.left;
    const top = from.bottom + height > innerHeight - 8 ? from.top - height : from.bottom;
    list.current.style.left = `${Math.max(8, left)}px`;
    list.current.style.top = `${Math.max(8, top)}px`;
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", away);
    document.addEventListener("scroll", away, true);
    const close = () => setOpen(false);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("scroll", away, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);
  const keys = (e: React.KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") {
      setOpen(false);
      button.current?.focus();
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const all = [...(list.current?.querySelectorAll<HTMLElement>("button, a") ?? [])];
      const at = all.indexOf(document.activeElement as HTMLElement);
      const next = e.key === "ArrowDown" ? at + 1 : at < 0 ? -1 : at - 1; // from the button, up goes to the last
      all.at(next % all.length)?.focus();
    }
  };
  return (
    <div className="holds" ref={box} onKeyDown={keys}>
      <button ref={button} type="button" className={className} aria-label={name} aria-expanded={open} onClick={() => setOpen(!open)}>
        {label}
      </button>
      {open && (
        <div ref={list} className="menu" onClick={(e) => (e.target as HTMLElement).closest("button, a") && setOpen(false)}>
          {children}
        </div>
      )}
    </div>
  );
}
