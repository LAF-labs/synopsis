import { useMemo } from "react";
import { speakerColor } from "../format";
import type { Utterance } from "../types";

const LANE = 18;

/** The shape of a talk: one lane per speaker, in time. The evidence for the chosen line is highlighted. */
export function Lanes({ utterances, lanes, length, lit }: {
  utterances: Utterance[];
  lanes: number[];
  length: number;
  lit: Set<number>;
}) {
  const height = lanes.length * LANE;
  const talk = useMemo(
    () =>
      utterances.map((u) => (
        <rect
          key={u.id}
          x={u.start_ms}
          width={Math.max(u.end_ms - u.start_ms, length / 600)}
          y={lanes.indexOf(u.speaker ?? 0) * LANE + 3}
          height={LANE - 6}
          fill={speakerColor(u.speaker)}
        />
      )),
    [utterances, lanes, length],
  );
  return (
    <svg className="lanes" style={{ height }} viewBox={`0 0 ${Math.max(1, length)} ${height}`} preserveAspectRatio="none" aria-hidden="true">
      {lanes.map((idx, i) => (
        <rect key={idx} className="bed" x={0} width={length} y={i * LANE + LANE / 2 - 0.5} height={1} />
      ))}
      {utterances
        .filter((u) => lit.has(u.id))
        .map((u) => (
          <rect key={u.id} x={u.start_ms - length / 250} width={u.end_ms - u.start_ms + length / 125} y={0} height={height} fill="var(--mark)" />
        ))}
      {talk}
    </svg>
  );
}

/** The same picture in a list, from a coarse summary. */
export function MiniLanes({ shape }: { shape: number[] }) {
  const used = [...new Set(shape.filter(Boolean))].sort((a, b) => a - b);
  const lanes = Math.max(2, used.length);
  return (
    <svg className="mini" viewBox={`0 0 ${Math.max(1, shape.length)} ${lanes}`} preserveAspectRatio="none" aria-hidden="true">
      {shape.map((s, i) => s > 0 && <rect key={i} x={i} width={1.02} y={used.indexOf(s) + 0.14} height={0.72} fill={speakerColor(s - 1)} />)}
    </svg>
  );
}
