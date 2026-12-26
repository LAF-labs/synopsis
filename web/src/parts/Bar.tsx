import type { ReactNode } from "react";
import { Link } from "../router";
import { Icon } from "./Icon";
import { useShelf } from "./Shell";

/** The top of every page: where you are on the left, what you can do on the right. */
export function Bar({ title, back, children }: { title: ReactNode; back?: string; children?: ReactNode }) {
  const { setSide } = useShelf();
  return (
    <div className="bar">
      {back ? (
        <Link href={back} className="btn icon" aria-label="기록 목록으로">
          <Icon name="back" />
        </Link>
      ) : (
        <button type="button" className="btn icon side-open" aria-label="메뉴 열기" onClick={() => setSide(true)}>
          <Icon name="side" />
        </button>
      )}
      <h1>{title}</h1>
      <div className="push">{children}</div>
    </div>
  );
}

/** One of a few. */
export function Choice<T extends string | number>({ name, value, options, onChange }: {
  name: string;
  value: T;
  options: readonly (readonly [T, string])[];
  onChange: (value: T) => void;
}) {
  return (
    <div className="choice" role="radiogroup" aria-label={name}>
      {options.map(([v, label]) => (
        <label key={v}>
          <input type="radio" name={name} checked={value === v} onChange={() => onChange(v)} />
          <span>{label}</span>
        </label>
      ))}
    </div>
  );
}
