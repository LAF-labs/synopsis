import { useEffect, useState } from "react";
import { ApiError } from "../api";

interface Message {
  id: number;
  text: string;
  bad: boolean;
  undo?: () => void;
}
let next = 1;
let show: (m: Message) => void = () => {};

export function say(text: string, undo?: () => void): void {
  show({ id: next++, text, bad: false, undo });
}
export function fail(error: unknown): void {
  show({ id: next++, text: error instanceof ApiError ? error.message : "문제가 생겼습니다. 다시 해 주세요.", bad: true });
}

export function Toasts() {
  const [list, set] = useState<Message[]>([]);
  useEffect(() => {
    show = (m) => {
      set((old) => [...old.slice(-2), m]);
      setTimeout(() => set((old) => old.filter((x) => x.id !== m.id)), m.undo || m.bad ? 8000 : 4000);
    };
  }, []);
  const drop = (id: number) => set((old) => old.filter((x) => x.id !== id));
  return (
    <div className="toasts" role="status">
      {list.map((m) => (
        <div key={m.id} className={m.bad ? "toast bad" : "toast"}>
          {m.text}
          {m.undo && (
            <button
              type="button"
              onClick={() => {
                m.undo?.();
                drop(m.id);
              }}
            >
              되돌리기
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
