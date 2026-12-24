import { clock } from "../format";
import type { Passage } from "../types";

/** Cuts a talk where a passage begins, so that each title leaves the top together with its own lines. */
export function byPassage<Row extends object>(rows: Row[]): Row[][] {
  const parts: Row[][] = [];
  for (const row of rows) {
    if (!parts.length || "p" in row) parts.push([]);
    parts.at(-1)?.push(row);
  }
  return parts;
}

/** What a stretch of the talk was about. Written, so it lies on white paper between the lines that were said. */
export function PassageHead({ passage, onPick, children }: {
  passage: Passage;
  onPick?: (cites: number[]) => void;
  children?: React.ReactNode;
}) {
  return (
    <>
      <h3 className="passage-title" id={`p${passage.id}`}>
        <span className="num quiet small">{clock(passage.start_ms)}</span>
        <span>{passage.title}</span>
      </h3>
      <div className="passage">
        <ul>
          {passage.points.map((p) => (
            <li key={p.text}>
              {onPick ? (
                <button type="button" title="근거가 된 말 보기" onClick={() => onPick(p.cites)}>
                  {p.text}
                </button>
              ) : (
                p.text
              )}
              {p.flags.map((f) => (
                <span key={f} className="doubt">
                  {f}
                </span>
              ))}
            </li>
          ))}
        </ul>
        {children}
      </div>
    </>
  );
}

export type Reading = "all" | "points";

export function ReadingChoice({ reading, set }: { reading: Reading; set: (r: Reading) => void }) {
  return (
    <fieldset className="reading">
      <legend className="sr">원문 보기</legend>
      {(
        [
          ["all", "오간 말 모두"],
          ["points", "대목별 요점만"],
        ] as const
      ).map(([value, name]) => (
        <label key={value}>
          <input type="radio" name="reading" checked={reading === value} onChange={() => set(value)} />
          <span>{name}</span>
        </label>
      ))}
    </fieldset>
  );
}
