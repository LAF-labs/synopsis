import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { clock, speakerName } from "../format";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { PassageHead, type Reading, ReadingChoice, byPassage } from "../parts/Passage";
import { useAlone } from "../parts/Shell";
import { Wave, type WaveHandle } from "../parts/Wave";
import { letter } from "../parts/letter";
import { fail, say } from "../parts/toast";
import { take } from "../recorder/handoff";
import { Line } from "../recorder/line";
import { type Source, listen } from "../recorder/microphone";
import { Room } from "../recorder/room";
import { go } from "../router";
import { AskBox, ideas } from "../record/Ask";
import type { Answer, Note, Passage, RecordData, Utterance } from "../types";

/** While people talk. Calm on purpose: the talk matters, not the screen. */
export function RecordingPage({ record, onDone }: { record: RecordData; onDone: () => void }) {
  useAlone();
  const [title, setTitle] = useState(record.title);
  const wave = useRef<WaveHandle>(null);
  const [state, setState] = useState<"off" | "on" | "paused" | "ending">("off");
  const [connection, setConnection] = useState<"connecting" | "open" | "lost">("connecting");
  const [ms, setMs] = useState(record.duration_ms);
  const [said, setSaid] = useState<Utterance[]>(record.utterances);
  const [notes, setNotes] = useState<Note[]>(record.notes);
  const [passages, setPassages] = useState<Passage[]>(record.passages);
  const [answers, setAnswers] = useState<Answer[]>(record.questions);
  const [reading, setReading] = useState<Reading>("all");
  const [voice, setVoice] = useState({ on: false, waiting: 0 });
  const [captions, setCaptions] = useState(true);
  const [memo, setMemo] = useState("");
  const [cover, setCover] = useState<"" | "curtain" | "stage">("");
  const [ending, setEnding] = useState(false);
  const source = useRef<Source | null>(null);
  const line = useRef<Line | null>(null);
  const talk = useRef<HTMLDivElement>(null);
  const quietSince = useRef(Date.now());
  const [silent, setSilent] = useState(false);
  const [noisy, setNoisy] = useState(false);

  const begin = useCallback(
    async (ready?: Source | null) => {
      try {
        const s = ready ?? (await listen("", false));
        source.current = s;
        // Sound that is still on its way goes on with the same line after the microphone was lost.
        const kept = line.current?.over ? null : line.current;
        const l = kept ?? new Line(record.id, {
          onState: setConnection,
          onReady: setCaptions,
          onSaid: (u) => setSaid((old) => [...old, u].sort((a, b) => a.start_ms - b.start_ms)),
          onTranslated: (lines) => setSaid((old) => old.map((u) => (lines[u.id] ? { ...u, translated: lines[u.id] as string } : u))),
          onPassage: (p) => setPassages((old) => [...old.filter((o) => o.id !== p.id), p].sort((a, b) => a.start_ms - b.start_ms)),
          onVoice: (on, waiting) => setVoice({ on, waiting }),
          onEnd: (reason) => {
            void source.current?.stop();
            source.current = null;
            setState("off");
            say(reason);
          },
        });
        line.current = l;
        quietSince.current = Date.now();
        const room = new Room();
        s.onSound = (samples, peak) => {
          setNoisy(room.hear(samples)); // before the samples are handed over
          l.push(samples);
          setMs(l.ms);
          wave.current?.add(samples);
          if (peak > 0.02) quietSince.current = Date.now();
          setSilent(Date.now() - quietSince.current > 20_000);
        };
        s.onLost = () => {
          say("마이크가 빠졌습니다. 여기까지는 저장했습니다. 다시 연결하고 이어서 녹음하세요.");
          void s.stop();
          source.current = null;
          setState("off");
        };
        setState("on");
      } catch (e) {
        fail(e);
      }
    },
    [record.id],
  );

  useEffect(() => {
    const ready = take(record.id);
    if (ready) void begin(ready);
    return () => {
      void source.current?.stop();
      line.current?.close();
    };
  }, [record.id, begin]);

  // Keep a phone or laptop from falling asleep, and ask before the page is closed.
  useEffect(() => {
    if (state === "off") return;
    let lock: WakeLockSentinel | null = null;
    const hold = () => {
      if (document.visibilityState === "visible")
        navigator.wakeLock?.request("screen").then(
          (l) => (lock = l),
          () => {},
        );
    };
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    hold();
    document.addEventListener("visibilitychange", hold);
    window.addEventListener("beforeunload", warn);
    return () => {
      void lock?.release();
      document.removeEventListener("visibilitychange", hold);
      window.removeEventListener("beforeunload", warn);
    };
  }, [state]);

  // Follow the talk, unless the reader scrolled back.
  const follow = useRef(true);
  useEffect(() => {
    const box = talk.current;
    if (box && follow.current) box.scrollTop = box.scrollHeight;
  }, [said, notes, passages, reading, voice.on]);

  const pause = () => {
    source.current?.pause();
    setState("paused");
  };
  const resume = () => {
    source.current?.resume();
    quietSince.current = Date.now();
    setState("on");
  };
  const note = (kind: Note["kind"], text: string) => {
    const at_ms = Math.round(line.current?.ms ?? ms);
    if (state === "on") wave.current?.mark();
    api.post<{ id: number }>(`/records/${record.id}/notes`, { kind, at_ms, text }).then(({ id }) => {
      setNotes((old) => [...old, { id, kind, at_ms, text, by: "" }]);
    }, fail);
  };
  const addMemo = (e: FormEvent) => {
    e.preventDefault();
    if (!memo.trim()) return;
    note("memo", memo.trim());
    setMemo("");
  };
  const finish = async () => {
    setEnding(false);
    setState("ending");
    try {
      await source.current?.stop();
      source.current = null;
      const l = line.current;
      if (l) {
        await l.drained();
        await api.post(`/records/${record.id}/finish`, { bytes: l.total });
        l.close();
      } else await api.post(`/records/${record.id}/finish`, {});
      onDone();
    } catch (e) {
      fail(e);
      setState("off");
    }
  };

  const named = useRef(record.title);
  const rename = () => {
    const clean = title.trim();
    if (!clean) return setTitle(named.current);
    if (clean !== named.current) api.patch(`/records/${record.id}`, { title: clean }).then(() => (named.current = clean), fail);
  };

  const mark = useRef(note);
  mark.current = note;
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement).closest("input, textarea, dialog");
      if (e.key === "F2" || (!typing && letter(e) === "m" && !e.ctrlKey && !e.metaKey)) {
        e.preventDefault();
        if (source.current) mark.current("flag", "");
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

  const going = state === "on" || state === "paused";
  const lost = state !== "off" && connection === "lost";
  const status =
    state === "on" ? "녹음 중" : state === "paused" ? "잠시 멈춤" : state === "ending" ? "저장하는 중" : "녹음이 멈춰 있습니다";
  const rows = [
    ...passages.map((p) => ({ at: p.start_ms, p })),
    ...(reading === "all" ? said.map((u) => ({ at: u.start_ms, u })) : []),
    ...notes.map((n) => ({ at: n.at_ms, n })),
  ].sort((a, b) => a.at - b.at);
  const ask = async (question: string) => {
    try {
      const a = await api.post<Answer>(`/records/${record.id}/ask`, { question });
      setAnswers((old) => [...old, a]);
      return true;
    } catch (e) {
      fail(e);
      return false;
    }
  };
  const [lit, setLit] = useState<Set<number>>(new Set());
  const reach = (element: string) => {
    follow.current = false;
    requestAnimationFrame(() => document.getElementById(element)?.scrollIntoView({ block: "center", behavior: "smooth" }));
  };
  const pick = (cites: number[]) => {
    setReading("all");
    setLit(new Set(cites));
    reach(`u${cites[0]}`);
  };
  const [side, setSide] = useState<"memo" | "points" | "ask">("memo"); // on a phone there is room for one

  return (
    <main className="booth">
      <header className="top">
        <input
          className="named"
          aria-label="제목"
          maxLength={120}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          onBlur={rename}
          onKeyDown={(e) => e.key === "Enter" && !e.nativeEvent.isComposing && e.currentTarget.blur()}
        />
        {going && (
          <div className="row">
            <button type="button" className="btn bare" onClick={() => setCover("curtain")}>
              <Icon name="hide" /> 화면 가리기
            </button>
            <button type="button" className="btn bare" onClick={() => setCover("stage")}>
              <Icon name="big" /> 크게 보기
            </button>
          </div>
        )}
      </header>
      <div className="notices">
        {lost && (
          <p className="notice bad">
            {state === "ending"
              ? "서버와 연결이 끊겨 아직 옮기지 못한 소리가 있습니다. 다시 연결되면 옮기고 끝냅니다. 이 창을 닫지 마세요."
              : "서버와 연결이 끊겼습니다. 녹음은 이 기기에서 계속되고, 다시 연결되면 빠짐없이 옮깁니다. 이 창을 닫지 마세요."}
          </p>
        )}
        {silent && state === "on" && (
          <p className="notice">
            한동안 소리가 거의 들리지 않습니다. 마이크가 꺼져 있거나 너무 먼지 확인해 주세요.
          </p>
        )}
        {noisy && !silent && state === "on" && (
          <p className="notice">
            말소리가 주변 소리에 묻혀 잘못 받아쓸 수 있습니다. 마이크를 말하는 사람 가까이 옮겨 주세요.
          </p>
        )}
        {!captions && going && (
          <p className="notice">
            실시간 받아쓰기는 쉬고 있습니다. 녹음은 되고 있으며, 끝낸 뒤에 받아씁니다.
          </p>
        )}
      </div>

      <div
        className="talk"
        ref={talk}
        role="log"
        aria-label="받아쓴 말"
        tabIndex={0}
        onScroll={(e) => {
          const b = e.currentTarget;
          follow.current = b.scrollHeight - b.scrollTop - b.clientHeight < 80;
        }}
      >
        {passages.length > 0 && <ReadingChoice reading={reading} set={setReading} />}
        <div className={said.some((u) => u.speaker !== null) ? "script-lines" : "script-lines nameless"}>
          {byPassage(rows).map((part) => (
            <section key={part[0] && "p" in part[0] ? part[0].p.id : 0}>
              {part.map((r) =>
                "p" in r ? (
                  <PassageHead key={`p${r.p.id}`} passage={r.p} onPick={pick} />
                ) : "u" in r ? (
                  <div key={`u${r.u.id}`} id={`u${r.u.id}`} className={lit.has(r.u.id) ? "line lit" : "line"}>
                    <span className="at">
                      <span>{clock(r.u.start_ms)}</span>
                    </span>
                    <span className="who" style={{ color: `var(--s${(r.u.speaker ?? 0) % 8})` }}>
                      <span>{r.u.speaker === null ? "" : speakerName(record.speakers, r.u.speaker)}</span>
                    </span>
                    <div className="said words">
                      <p>
                        <span>{r.u.text}</span>
                      </p>
                      {r.u.translated && <p className="translated">{r.u.translated}</p>}
                    </div>
                  </div>
                ) : (
                  <MarginNote key={`n${r.n.id}`} note={r.n} />
                ),
              )}
            </section>
          ))}
          {!rows.length && (
            <p className="quiet first">
              {going ? "말하면 여기에 받아씁니다. 다듬은 원문과 정리는 녹음을 끝낸 뒤에 나옵니다." : "아직 받아쓴 말이 없습니다."}
            </p>
          )}
          {going && (voice.on || voice.waiting > 0) && (
            <p className="hearing">
              <i />
              <i />
              <i />
              <span className="sr">받아쓰는 중</span>
            </p>
          )}
        </div>
      </div>

      <aside data-side={side}>
        <div className="sides">
          {(
            [
              ["memo", "메모"],
              ["points", "요점"],
              ["ask", "묻기"],
            ] as const
          ).map(([key, name]) => (
            <button key={key} type="button" aria-pressed={side === key} onClick={() => setSide(key)}>
              {name}
            </button>
          ))}
        </div>
        <form className="field side-memo" onSubmit={addMemo}>
          <label htmlFor="memo">메모</label>
          <textarea
            id="memo"
            className="input"
            maxLength={2000}
            placeholder="떠오른 것을 적고 Enter"
            value={memo}
            onChange={(e) => setMemo(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) addMemo(e);
            }}
          />
          <div className="row">
            <p className="hint">지금 시각에 끼워 넣습니다.</p>
            <button className="btn plain small" disabled={!memo.trim()}>
              메모 넣기
            </button>
          </div>
        </form>
        <section className="side-points" aria-labelledby="points">
          <h2 id="points">지금까지 나온 이야기</h2>
          {passages.length ? (
            <ol>
              {passages.map((p) => (
                <li key={p.id}>
                  <button type="button" onClick={() => reach(`p${p.id}`)}>
                    <span className="num quiet">{clock(p.start_ms)}</span>
                    <strong>{p.title}</strong>
                  </button>
                </li>
              ))}
            </ol>
          ) : (
            <p className="quiet small">이야기가 쌓이면 대목마다 제목과 요점을 붙입니다.</p>
          )}
        </section>
        <div className="side-ask">
          {said.length > 2 ? (
            <AskBox title="지금까지 나온 말에 묻기" ideas={ideas(record.form.id)} answers={answers} onAsk={ask} onPick={pick} />
          ) : (
            <section className="ask">
              <h2>지금까지 나온 말에 묻기</h2>
              <p className="quiet small">몇 마디 오가면 녹음하면서도 물어볼 수 있습니다.</p>
            </section>
          )}
        </div>
      </aside>

      <footer className="deck" data-state={state}>
        <div className="count">
          <p role="status">
            {state === "on" && <i className="live-dot" />}
            <strong>{status}</strong>
          </p>
          <span className="clock" role="timer" aria-label="녹음 시간">
            {clock(ms)}
          </span>
        </div>
        <Wave ref={wave} on={state === "on"} />
        <div className="controls">
          {going && (
            <button type="button" className="btn plain" aria-label="방금 한 말 중요 표시" onClick={() => note("flag", "")}>
              <Icon name="flag" /> 중요 표시 <kbd>M</kbd>
            </button>
          )}
          {state === "on" && (
            <button type="button" className="btn plain" onClick={pause}>
              <Icon name="pause" /> 잠시 멈춤
            </button>
          )}
          {state === "paused" && (
            <button type="button" className="btn" onClick={resume}>
              <Icon name="mic" /> 이어서 녹음
            </button>
          )}
          {state === "off" && (
            <>
              <button type="button" className="btn plain" onClick={() => go("/")}>
                나중에
              </button>
              <button type="button" className="btn" onClick={() => begin()}>
                <Icon name="mic" /> 이어서 녹음
              </button>
            </>
          )}
          <button type="button" className="btn stop" disabled={state === "ending"} onClick={() => setEnding(true)}>
            녹음 끝내기
          </button>
        </div>
      </footer>

      {cover === "stage" && (
        <Stage said={said} status={status} two={!!record.other_language} onClose={() => setCover("")} />
      )}
      {cover === "curtain" && (
        <div className="curtain" role="dialog" aria-modal="true" aria-label="화면을 가렸습니다">
          <strong>{status}</strong>
          <span className="clock">{clock(ms)}</span>
          {lost && <p className="problem">서버 연결 끊김. 녹음은 계속됩니다.</p>}
          <button type="button" className="btn plain" autoFocus onClick={() => setCover("")}>
            다시 보기
          </button>
        </div>
      )}
      {ending && (
        <Dialog title="녹음을 끝낼까요?" submit="녹음 끝내기" cancel="계속하기" onSubmit={finish} onClose={() => setEnding(false)}>
          <p>{clock(ms)} 동안 녹음했습니다. 끝내면 누가 말했는지 나누고 양식에 맞춰 정리합니다.</p>
        </Dialog>
      )}
    </main>
  );
}

/** The last words in big letters: for someone who hears badly, or who reads the other language. */
function Stage({ said, status, two, onClose }: { said: Utterance[]; status: string; two: boolean; onClose: () => void }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div className="stage" role="dialog" aria-modal="true" aria-label="크게 보기">
      <header className="row">
        <strong style={{ color: "var(--seal)" }}>{status}</strong>
        <button type="button" className="btn plain" autoFocus onClick={onClose}>
          작게 보기
        </button>
      </header>
      <div role="log">
        {said.slice(-3).map((u) => (
          <div key={u.id} style={{ borderColor: `var(--s${(u.speaker ?? 0) % 8})` }}>
            <p className="said">{u.text}</p>
            {two && <p className="written">{u.translated || " "}</p>}
          </div>
        ))}
        {!said.length && <p className="quiet">말하면 여기에 크게 나옵니다.</p>}
      </div>
    </div>
  );
}

export function MarginNote({ note, onDelete }: { note: Note; onDelete?: () => void }) {
  return (
    <div className="margin-note">
      <span className="at">
        <span>{clock(note.at_ms)}</span>
      </span>
      <p>{note.kind === "flag" ? "중요 표시" : note.text}</p>
      {onDelete && (
        <button type="button" className="btn bare small" aria-label={note.kind === "flag" ? "중요 표시 지우기" : "메모 지우기"} onClick={onDelete}>
          <Icon name="close" size={16} />
        </button>
      )}
    </div>
  );
}
