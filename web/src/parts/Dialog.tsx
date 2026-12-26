import { type FormEvent, type ReactNode, useEffect, useId, useRef } from "react";

interface Props {
  title: string;
  children?: ReactNode;
  onClose: () => void;
  onSubmit?: () => void;
  submit?: string;
  busy?: boolean;
  danger?: boolean;
  cancel?: string;
}

/** The browser's own dialog: it keeps the focus inside and closes with Escape. */
export function Dialog({ title, children, onClose, onSubmit, submit, busy, danger, cancel }: Props) {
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
      className="dialog"
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <form onSubmit={send}>
        <h2 id={id}>{title}</h2>
        {children && <div className="form">{children}</div>}
        <div className="ends">
          <button type="button" className="btn" onClick={onClose}>
            {cancel ?? (onSubmit ? "취소" : "닫기")}
          </button>
          {onSubmit && (
            <button className={danger ? "btn main-action risky" : "btn main-action"} disabled={busy}>
              {submit}
            </button>
          )}
        </div>
      </form>
    </dialog>
  );
}
