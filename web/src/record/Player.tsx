import { type PointerEvent, type RefObject, useEffect, useMemo, useRef, useState } from "react";
import { clock, speakerColor, speakerName } from "../format";
import { Icon } from "../parts/Icon";
import { Lanes } from "../parts/Lanes";
import type { RecordData } from "../types";

interface Props {
  record: RecordData;
  lit: Set<number>;
  audio: RefObject<HTMLAudioElement | null>;
  position: RefObject<number>; // milliseconds, also where there is no sound any more
  onSeek: (ms: number) => void;
}

const SPEEDS = [0.75, 1, 1.25, 1.5, 2];

/** The talk at a glance: what it was about, who spoke when, where the evidence is, and where the sound is now. */
export function Player({ record, lit, audio, position, onSeek }: Props) {
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [at, setAt] = useState(0); // kept here, so that only this strip is drawn again while playing
  const track = useRef<HTMLDivElement>(null);
  const kept = record.audio === "kept";
  const length = record.duration_ms;
  const lanes = useMemo(
    () => [...new Set(record.utterances.map((u) => u.speaker ?? 0))].sort((a, b) => a - b),
    [record.utterances],
  );
  const { passages } = record;
  const here = passages.findLastIndex((p) => p.start_ms <= at + 50);

  useEffect(() => {
    if (audio.current) audio.current.playbackRate = speed;
  }, [audio, speed]);

  useEffect(() => {
    let frame = 0;
    const tick = () => {
      setAt(position.current);
      frame = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(frame);
  }, [position]);

  const toggle = () => {
    const a = audio.current;
    if (a?.paused) void a.play().catch(() => {});
    else a?.pause();
  };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== " " || (e.target as HTMLElement).closest("input, textarea, select, button, a, dialog, summary")) return;
      e.preventDefault();
      toggle();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  const skip = (by: number) => onSeek(Math.min(length, Math.max(0, position.current + by)));
  const seek = (e: PointerEvent) => {
    const box = track.current?.getBoundingClientRect();
    if (box && (e.type === "pointerdown" || e.buttons)) onSeek(Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)) * length);
  };
  return (
    <div className="player">
      <div className="keys-row">
        {kept ? (
          <>
            <button type="button" className="btn bare skip" aria-label="10초 앞으로 돌아가기" title="10초 앞으로 돌아가기" onClick={() => skip(-10_000)}>
              <Icon name="back10" />
            </button>
            <button type="button" className="btn play" aria-label={playing ? "멈추기" : "듣기"} onClick={toggle}>
              <Icon name={playing ? "pause" : "play"} />
            </button>
            <button type="button" className="btn bare skip" aria-label="10초 건너뛰기" title="10초 건너뛰기" onClick={() => skip(10_000)}>
              <Icon name="next10" />
            </button>
          </>
        ) : (
          <span className="quiet small">음성 없음</span>
        )}
      </div>
      <div className="times num">
        <span>
          {clock(at)}
          <span className="quiet"> / {clock(length)}</span>
        </span>
        {kept && (
          <label className="speed">
            <span className="sr">듣는 속도</span>
            <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
              {SPEEDS.map((s) => (
                <option key={s} value={s}>
                  {s}배속
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div className="names" aria-hidden="true">
        {lanes.map((i) => (
          <span key={i} style={{ color: speakerColor(i) }}>
            {speakerName(record.speakers, i)}
          </span>
        ))}
      </div>
      {passages.length > 1 && (
        <ol className="chapters" aria-label="대목">
          {passages.map((p, i) => {
            const end = passages[i + 1]?.start_ms ?? length;
            const from = i ? p.start_ms : 0;
            return (
              <li key={p.id} style={{ width: `${(Math.max(0, end - from) / Math.max(1, length)) * 100}%` }}>
                <button type="button" title={`${clock(p.start_ms)} ${p.title}`} aria-current={i === here ? "true" : undefined} onClick={() => onSeek(p.start_ms)}>
                  <span>{p.title}</span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
      <div
        ref={track}
        className="track"
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          seek(e);
        }}
        onPointerMove={seek}
      >
        <Lanes utterances={record.utterances} lanes={lanes} length={length} lit={lit} />
        <i className="needle" style={{ left: `${(at / Math.max(1, length)) * 100}%` }} />
        <input
          type="range"
          className="sr"
          aria-label="들을 위치"
          min={0}
          max={length}
          step={5000}
          value={at}
          aria-valuetext={clock(at)}
          onChange={(e) => onSeek(Number(e.target.value))}
        />
      </div>
      {kept && (
        <audio
          ref={audio}
          src={`/api/records/${record.id}/audio?ms=${record.joined_ms || record.duration_ms}`} // another file once more was recorded
          preload="metadata"
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
        />
      )}
    </div>
  );
}
