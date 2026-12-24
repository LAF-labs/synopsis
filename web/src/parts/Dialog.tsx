import { type FormEvent, type ReactNode, useEffect, useId, useRef } from "react";

interface Props {
  title: string;
  children: ReactNode;
  onClose: () => void;
  onSubmit?: () => void;
  submit?: string;
  busy?: boolean;
  danger?: boolean;
  cancel?: string;
  low?: boolean; // rises from the bottom, near the thumb
}

/** The browser's own dialog: it keeps the focus inside and closes with Escape. */
export function Dialog({ title, children, onClose, onSubmit, submit, busy, danger, cancel, low }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  const send = (e: FormEvent) => {
    e.preventDefault();
    if (!busy) onSubmit?.();
  };
  return (
    <dialog
      ref={ref}
      className={danger ? "danger" : low ? "low" : undefined}
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <form onSubmit={send}>
        <h2 id={id}>{title}</h2>
        <div className="body">
          {children}
          <div className="actions">
            <button type="button" className="btn plain" onClick={onClose}>
              {cancel ?? (onSubmit ? "취소" : "닫기")}
            </button>
            {onSubmit && (
              <button className={danger ? "btn stop" : "btn"} disabled={busy}>
                {submit}
              </button>
            )}
          </div>
        </div>
      </form>
    </dialog>
  );
}
