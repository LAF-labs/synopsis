import { clock } from "../format";
import type { Passage } from "../types";
import { Choice } from "./Bar";

/** Cuts a talk where a passage begins, so that each title leaves the top together with its own lines. */
export function byPassage<Row extends object>(rows: Row[]): Row[][] {
  const parts: Row[][] = [];
  for (const row of rows) {
    if (!parts.length || "p" in row) parts.push([]);
    parts.at(-1)?.push(row);
  }
  return parts;
}

/** What a stretch of the talk was about. */
export function PassageHead({ passage, onPick }: { passage: Passage; onPick: (cites: number[]) => void }) {
  return (
    <>
      <h3 className="passage-title" id={`p${passage.id}`}>
        <span>{passage.title}</span>
        <span className="num small dim">{clock(passage.start_ms)}</span>
      </h3>
      <ul className="passage">
        {passage.points.map((p) => (
          <li key={p.text}>
            <button type="button" onClick={() => onPick(p.cites)}>
              {p.text}
            </button>
            {p.flags.map((f) => (
              <span key={f} className="doubt">
                {f}
              </span>
            ))}
          </li>
        ))}
      </ul>
    </>
  );
}

export type Reading = "all" | "points";

export function ReadingChoice({ reading, set }: { reading: Reading; set: (r: Reading) => void }) {
  return (
    <Choice
      name="원문 보기"
      value={reading}
      options={[
        ["all", "모두"],
        ["points", "요점만"],
      ]}
      onChange={set}
    />
  );
}
