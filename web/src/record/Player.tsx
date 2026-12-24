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

/** The talk at a glance: who spoke when, where the evidence is, and where the sound is now. */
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

  const seek = (e: PointerEvent) => {
    const box = track.current?.getBoundingClientRect();
    if (box && (e.type === "pointerdown" || e.buttons)) onSeek(Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)) * length);
  };
  return (
    <div className="player">
      {kept ? (
        <button type="button" className="btn play" aria-label={playing ? "멈추기" : "듣기"} onClick={toggle}>
          <Icon name={playing ? "pause" : "play"} />
        </button>
      ) : (
        <span className="quiet small">음성 없음</span>
      )}
      <div className="names" aria-hidden="true">
        {lanes.map((i) => (
          <span key={i} style={{ color: speakerColor(i) }}>
            {speakerName(record.speakers, i)}
          </span>
        ))}
      </div>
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
      <div className="times num">
        <span>
          {clock(at)} / {clock(length)}
        </span>
        {kept && (
          <label>
            <span className="sr">듣는 속도</span>
            <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
              {[0.75, 1, 1.25, 1.5, 2].map((s) => (
                <option key={s} value={s}>
                  {s}배속
                </option>
              ))}
            </select>
          </label>
        )}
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
