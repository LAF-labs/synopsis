import { type FormEvent, memo, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { clock, josa, speakerColor, speakerName } from "../format";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { Menu } from "../parts/Menu";
import { PassageHead, type Reading, ReadingChoice } from "../parts/Passage";
import { MarginNote } from "../pages/Recording";
import type { RecordData, Speaker, Utterance } from "../types";

interface Props {
  record: RecordData;
  locked: boolean;
  lit: Set<number>;
  playing: number;
  reading: Reading;
  onReading: (r: Reading) => void;
  onPick: (cites: number[]) => void;
  onPlay: (ms: number) => void;
  onCited: (utterance: number) => void;
  act: (work: Promise<unknown>, done?: string) => Promise<boolean>;
}

/** What was said, word for word. */
export function TalkSheet({ record, locked, lit, playing, reading, onReading, onPick, onPlay, onCited, act }: Props) {
  const [naming, setNaming] = useState<number | null>(null);
  const cited = useMemo(() => new Set(record.items.flatMap((i) => i.cites)), [record.items]);
  const rows = useMemo(
    () =>
      [
        ...record.passages.map((p) => ({ at: p.start_ms, p })),
        ...(reading === "all" ? record.utterances.map((u) => ({ at: u.start_ms, u })) : []),
        ...record.notes.map((n) => ({ at: n.at_ms, n })),
      ]
        .sort((a, b) => a.at - b.at)
        // The name stands only where the speaker changes, as in a script.
        .map((r, i, all) => {
          const before = all[i - 1];
          return "u" in r ? { ...r, same: !!before && "u" in before && before.u.speaker === r.u.speaker } : r;
        }),
    [record.passages, record.utterances, record.notes, reading],
  );
  const guessed = locked ? [] : record.speakers.filter((s) => s.guess && !s.name);
  const base = `/records/${record.id}`;
  const accept = () =>
    act(Promise.all(guessed.map((s) => api.patch(`${base}/speakers/${s.idx}`, { name: s.guess }))), "화자 이름을 붙였습니다");
  const handlers = useRef({ onPlay, onCited, act, setNaming });
  handlers.current = { onPlay, onCited, act, setNaming };
  return (
    <>
      {guessed.length > 0 && (
        <div className="notice guess" role="status">
          <p className="state look">
            {guessed.map((s) => `${speakerName([], s.idx)} ${s.guess}`).join(", ")}
          </p>
          <button type="button" className="btn" onClick={accept}>
            맞음
          </button>
          <button type="button" className="btn" onClick={() => setNaming(guessed[0]?.idx ?? 0)}>
            직접 적기
          </button>
        </div>
      )}
      {record.passages.length > 0 && <ReadingChoice reading={reading} set={onReading} />}
      {/* One flat list: a line keeps its half-written words when the passages come in or change */}
      {rows.map((r) =>
        "p" in r ? (
          <PassageHead key={`p${r.p.id}`} passage={r.p} onPick={onPick} />
        ) : "u" in r ? (
          <Line
            key={`u${r.u.id}`}
            base={base}
            u={r.u}
            same={r.same}
            speakers={record.speakers}
            locked={locked}
            lit={lit.has(r.u.id)}
            cited={cited.has(r.u.id)}
            playing={playing === r.u.id}
            sound={record.audio === "kept"}
            handlers={handlers}
          />
        ) : (
          <MarginNote
            key={`n${r.n.id}`}
            note={r.n}
            onDelete={locked ? undefined : () => act(api.delete(`${base}/notes/${r.n.id}`))}
          />
        ),
      )}
      {naming !== null && <NameDialog key={naming} {...{ record, act }} index={naming} onClose={() => setNaming(null)} />}
    </>
  );
}

interface LineProps {
  base: string;
  u: Utterance;
  same: boolean; // the speaker of the line before goes on
  speakers: Speaker[];
  locked: boolean;
  lit: boolean;
  cited: boolean;
  playing: boolean;
  sound: boolean;
  handlers: { current: Pick<Props, "onPlay" | "onCited" | "act"> & { setNaming: (n: number) => void } };
}

const Line = memo(function Line({ base, u, same, speakers, locked, lit, cited, playing, sound, handlers }: LineProps) {
  const [editing, setEditing] = useState(false);
  const { act, onPlay, onCited, setNaming } = handlers.current;
  const path = `${base}/utterances/${u.id}`;
  const change = (body: object) => act(api.patch(path, body));
  const name = speakerName(speakers, u.speaker);
  const next = Math.max(-1, ...speakers.map((s) => s.idx)) + 1;
  const css = ["line", same && "same", lit && "lit", playing && "playing", u.hidden && "hidden-words"].filter(Boolean).join(" ");
  const start = clock(u.start_ms);
  const speakerChoices = (
    <>
      <button type="button" onClick={() => setNaming(u.speaker ?? 0)}>
        이름 바꾸기
      </button>
      {speakers
        .filter((s) => s.idx !== u.speaker)
        .map((s) => (
          <button key={s.idx} type="button" onClick={() => change({ speaker: s.idx })}>
            이 말은 {speakerName(speakers, s.idx)}
          </button>
        ))}
      {next < 16 && (
        <button type="button" onClick={() => change({ speaker: next })}>
          이 말은 다른 사람
        </button>
      )}
    </>
  );
  return (
    // Touched, it takes the focus, and its tools come out
    <div className={css} id={`u${u.id}`} tabIndex={-1}>
      {!same && (
        <div className="who">
          {locked ? (
            <span style={{ color: speakerColor(u.speaker) }}>{name}</span>
          ) : (
            <Menu className="" label={<span style={{ color: speakerColor(u.speaker) }}>{name}</span>} name={`${name}, 화자 바꾸기`}>
              {speakerChoices}
            </Menu>
          )}
          <span className="num small dim">{start}</span>
        </div>
      )}
      <div className="words">
        {editing ? (
          <LineEditor
            text={u.text}
            onCancel={() => setEditing(false)}
            onSave={async (text) => {
              if (text === u.text || (await change({ text }))) setEditing(false);
            }}
            onSplit={async (text, at) => {
              const work = async () => {
                if (text !== u.text) await api.patch(path, { text });
                await api.post(`${path}/split`, { at });
              };
              if (await act(work(), "둘로 나눴습니다")) setEditing(false);
            }}
          />
        ) : (
          <>
            <p>{u.text}</p>
            {u.translated && <p className="translated">{u.translated}</p>}
            {u.doubt && !u.hidden && (
              <div className="misheard">
                <p className="doubt">{u.doubt}</p>
                <p className="dim">“{u.other}”</p>
                <div className="row">
                  {sound && (
                    <button type="button" className="btn" onClick={() => onPlay(u.start_ms)}>
                      들어 보기
                    </button>
                  )}
                  {!locked && (
                    <button type="button" className="btn" onClick={() => change({ settled: true })}>
                      적힌 숫자가 맞음
                    </button>
                  )}
                </div>
              </div>
            )}
            {(sound || !locked || cited) && (
              <div className="tools">
                {sound && (
                  <button type="button" className="btn num" title="여기부터 듣기" onClick={() => onPlay(u.start_ms)}>
                    <Icon name="play" /> {start}
                  </button>
                )}
                {!locked && (
                  <button type="button" className="btn icon" aria-label="고치기" onClick={() => setEditing(true)}>
                    <Icon name="pen" />
                  </button>
                )}
                {(!locked || cited) && (
                  <Menu label={<Icon name="more" />} name="이 말 다루기">
                    {cited && (
                      <button type="button" onClick={() => onCited(u.id)}>
                        정리에서 보기
                      </button>
                    )}
                    {!locked && (
                      <>
                        {same && speakerChoices}
                        <button type="button" onClick={() => change({ hidden: !u.hidden })}>
                          {u.hidden ? "다시 넣기" : "정리에서 빼기"}
                        </button>
                      </>
                    )}
                  </Menu>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
});

function LineEditor({ text, onSave, onSplit, onCancel }: {
  text: string;
  onSave: (text: string) => void;
  onSplit: (text: string, at: number) => void;
  onCancel: () => void;
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const [words, setWords] = useState(text);
  const [at, setAt] = useState(0);
  const divides = words.slice(0, at).trim() !== "" && words.slice(at).trim() !== "";
  const save = (e?: FormEvent) => {
    e?.preventDefault();
    if (words.trim()) onSave(words.trim());
  };
  return (
    <form className="edit" onSubmit={save}>
      <textarea
        ref={box}
        className="input"
        aria-label="받아쓴 말"
        autoFocus
        maxLength={4000}
        value={words}
        onChange={(e) => setWords(e.target.value)}
        onSelect={(e) => setAt(e.currentTarget.selectionStart)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            save();
          }
        }}
      />
      <div className="row">
        <button className="btn">저장</button>
        <button type="button" className="btn" onClick={onCancel}>
          취소
        </button>
        <button type="button" className="btn" disabled={!divides} onClick={() => onSplit(words, at)}>
          커서에서 나누기
        </button>
      </div>
    </form>
  );
}

function NameDialog({ record, index, act, onClose }: { record: RecordData; index: number; onClose: () => void } & Pick<Props, "act">) {
  const [names, setNames] = useState<Record<number, string>>(() =>
    Object.fromEntries(record.speakers.map((s) => [s.idx, s.name || s.guess])),
  );
  const [merge, setMerge] = useState<Record<number, number>>({});
  const save = async () => {
    const work = async () => {
      for (const s of record.speakers) {
        let into = merge[s.idx];
        // Three into two and two into one: all of them are one, and two is gone by the time three is moved
        while (into !== undefined && merge[into] !== undefined) into = merge[into];
        const name = (names[s.idx] ?? "").trim();
        if (into !== undefined) await api.patch(`/records/${record.id}/speakers/${s.idx}`, { merge_into: into });
        else if (name !== s.name) await api.patch(`/records/${record.id}/speakers/${s.idx}`, { name });
      }
    };
    if (await act(work(), "화자 이름을 바꿨습니다")) onClose();
  };
  const roles = record.form.roles;
  return (
    <Dialog title="화자 이름" submit="저장" onSubmit={save} onClose={onClose}>
      {record.speakers.map((s) => {
        const first = record.utterances.find((u) => u.speaker === s.idx);
        const targets = record.speakers.filter((o) => o.idx !== s.idx && (merge[o.idx] === undefined || merge[s.idx] === o.idx));
        return (
          <div key={s.idx} className="field">
            <label htmlFor={`name${s.idx}`} style={{ color: speakerColor(s.idx) }}>
              화자 {s.idx + 1}
            </label>
            {first && <p className="small dim">“{first.text.slice(0, 60)}”</p>}
            <div className="pair">
              <input
                id={`name${s.idx}`}
                className="input"
                list="roles"
                maxLength={40}
                autoFocus={s.idx === index}
                disabled={merge[s.idx] !== undefined}
                value={names[s.idx] ?? ""}
                onChange={(e) => setNames({ ...names, [s.idx]: e.target.value })}
              />
              {record.speakers.length > 1 && (
                <select
                  className="input"
                  aria-label={`화자 ${s.idx + 1} 합치기`}
                  value={merge[s.idx] ?? ""}
                  onChange={(e) => {
                    const now = { ...merge };
                    if (e.target.value) now[s.idx] = Number(e.target.value);
                    else delete now[s.idx];
                    setMerge(now);
                  }}
                >
                  <option value="">따로 두기</option>
                  {targets.map((o) => (
                    <option key={o.idx} value={o.idx}>
                      {josa(names[o.idx] || `화자 ${o.idx + 1}`, "과", "와")} 같은 사람
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>
        );
      })}
      <datalist id="roles">
        {roles.map((r) => (
          <option key={r} value={r} />
        ))}
      </datalist>
    </Dialog>
  );
}
