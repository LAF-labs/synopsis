import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { clock, speakerColor, speakerName } from "../format";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { PassageHead, type Reading, ReadingChoice, byPassage } from "../parts/Passage";
import { useAlone } from "../parts/Shell";
import { Wave, type WaveHandle } from "../parts/Wave";
import { letter } from "../parts/letter";
import { fail, say } from "../parts/toast";
import { take } from "../recorder/handoff";
import { BYTES_PER_MS, Line } from "../recorder/line";
import { type Source, listen } from "../recorder/microphone";
import { Room } from "../recorder/room";
import { Link } from "../router";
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
  const [left, setLeft] = useState(0); // ms of sound here that the server does not have, once the line is over
  const [opening, setOpening] = useState(false);
  const wanted = useRef<object | null>(null); // the microphone being opened, which takes a while
  const posted = useRef(false); // this page ended the recording itself

  /** Sound that is still on its way goes on, with the same line after the microphone was lost. */
  const lineOn = useCallback((): Line => {
    setLeft(0);
    const old = line.current;
    line.current = old
      ? old.over
        ? old.next()
        : old
      : new Line(record.id, {
          onState: setConnection,
          onReady: setCaptions,
          onSaid: (u) => setSaid((old) => [...old, u].sort((a, b) => a.start_ms - b.start_ms)),
          onTranslated: (lines) => setSaid((old) => old.map((u) => (lines[u.id] ? { ...u, translated: lines[u.id] as string } : u))),
          onPassage: (p) => setPassages((old) => [...old.filter((o) => o.id !== p.id), p].sort((a, b) => a.start_ms - b.start_ms)),
          onVoice: (on, waiting) => setVoice({ on, waiting }),
          onEnd: (reason, done) => {
            if (posted.current) return;
            const over = () => setLeft(line.current?.over ? line.current.unsaved / BYTES_PER_MS : 0);
            void source.current?.stop().then(over);
            source.current = null;
            over();
            setState("off");
            say(reason);
            if (done) onDone();
          },
        });
    return line.current;
  }, [record.id, onDone]);

  const begin = useCallback(
    async (ready?: Source | null) => {
      if (wanted.current) return;
      const me = {};
      wanted.current = me;
      setOpening(true);
      try {
        const s = ready ?? (await listen("", false));
        if (wanted.current !== me) return void s.stop(); // the page was left or the recording ended meanwhile
        source.current = s;
        const l = lineOn();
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
      } finally {
        if (wanted.current === me) giveUp();
      }
    },
    [lineOn],
  );
  const giveUp = () => {
    wanted.current = null;
    setOpening(false);
  };

  useEffect(() => {
    const ready = take(record.id);
    if (ready) void begin(ready);
    return () => {
      wanted.current = null;
      void source.current?.stop();
      line.current?.close();
    };
  }, [record.id, begin]);

  // Keep a phone or laptop from falling asleep, and ask before the page is closed.
  useEffect(() => {
    if (state === "off") return;
    let lock: WakeLockSentinel | null = null;
    let over = false;
    const hold = () => {
      if (document.visibilityState === "visible")
        navigator.wakeLock?.request("screen").then(
          (l) => {
            if (over || (lock && !lock.released)) void l.release(); // it came too late, or one is held already
            else lock = l;
          },
          () => {},
        );
    };
    hold();
    document.addEventListener("visibilitychange", hold);
    return () => {
      over = true;
      void lock?.release();
      document.removeEventListener("visibilitychange", hold);
    };
  }, [state]);
  useEffect(() => {
    if (state === "off" && !left) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [state, left]);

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
    return api.post<{ id: number }>(`/records/${record.id}/notes`, { kind, at_ms, text }).then(({ id }) => {
      setNotes((old) => [...old, { id, kind, at_ms, text, by: "" }]);
      return true;
    }, (e) => {
      fail(e);
      return false;
    });
  };
  const addMemo = async (e: FormEvent) => {
    e.preventDefault();
    const text = memo.trim();
    if (!text) return;
    setMemo("");
    // What could not be saved comes back, before what was typed meanwhile
    if (!(await note("memo", text))) setMemo((now) => [text, now].filter(Boolean).join(" "));
  };
  const finish = async () => {
    setEnding(false);
    giveUp();
    setState("ending");
    try {
      await source.current?.stop();
      source.current = null;
      // What was left behind here still goes along
      const l = line.current && (line.current.over && line.current.unsaved ? lineOn() : line.current);
      if (l && !l.over) {
        await l.drained();
        if (l.over) return; // ended elsewhere, or signed out: onEnd has said so
        posted.current = true;
        await api.post(`/records/${record.id}/finish`, { bytes: l.total });
        l.close();
      } else await api.post(`/records/${record.id}/finish`, {});
      onDone();
    } catch (e) {
      fail(e);
      setState("off");
      if (posted.current && line.current?.over) onDone(); // another window ended it at the same moment
    } finally {
      posted.current = false;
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
    state === "on" ? "녹음 중" : state === "paused" ? "멈춤" : state === "ending" ? "저장 중" : "녹음 멈춤";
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
    <main className="main booth">
      <header className="bar">
        {state === "off" && (
          <Link href="/" className="btn icon" aria-label="기록 목록으로">
            <Icon name="back" />
          </Link>
        )}
        <h1>
          <input
            className="titled"
            aria-label="제목"
            maxLength={120}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            onBlur={rename}
            onKeyDown={(e) => e.key === "Enter" && !e.nativeEvent.isComposing && e.currentTarget.blur()}
          />
        </h1>
        {going && (
          <div className="push">
            <button type="button" className="btn icon" aria-label="크게 보기" title="크게 보기" onClick={() => setCover("stage")}>
              <Icon name="big" />
            </button>
            <button type="button" className="btn icon" aria-label="화면 가리기" title="화면 가리기" onClick={() => setCover("curtain")}>
              <Icon name="hide" />
            </button>
          </div>
        )}
      </header>
      <div role="status">
        {lost && (
          <p className="notice state fail">
            {state === "ending"
              ? "서버와 연결이 끊겼습니다. 다시 연결되면 옮기고 끝냅니다. 창을 닫지 마세요"
              : "서버와 연결이 끊겼습니다. 녹음은 계속됩니다. 창을 닫지 마세요"}
          </p>
        )}
        {silent && state === "on" && <p className="notice state look">소리가 거의 들리지 않습니다. 마이크를 확인해 주세요</p>}
        {noisy && !silent && state === "on" && <p className="notice state look">주변 소리가 큽니다. 마이크를 말하는 사람 가까이 두세요</p>}
        {!captions && going && <p className="notice state look">실시간 받아쓰기가 쉬는 중입니다. 녹음은 되고 있습니다</p>}
        {left >= 1000 && state === "off" && (
          <p className="notice state look">
            아직 저장하지 못한 소리가 {Math.floor(left / 1000)}초 있습니다. 창을 닫지 말고 ‘이어서 녹음’이나 ‘녹음 끝내기’를 눌러 주세요
          </p>
        )}
      </div>

      <div className="duo">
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
          {byPassage(rows).map((part) => (
            <section key={part[0] && "p" in part[0] ? part[0].p.id : 0}>
              {part.map((r, i) => {
                if ("p" in r) return <PassageHead key={`p${r.p.id}`} passage={r.p} onPick={pick} />;
                if ("n" in r) return <MarginNote key={`n${r.n.id}`} note={r.n} />;
                const before = part[i - 1];
                const same = !!before && "u" in before && before.u.speaker === r.u.speaker;
                return (
                  <div key={`u${r.u.id}`} id={`u${r.u.id}`} className={["line", same && "same", lit.has(r.u.id) && "lit"].filter(Boolean).join(" ")}>
                    {!same && (
                      <div className="who">
                        {r.u.speaker !== null && <span style={{ color: speakerColor(r.u.speaker) }}>{speakerName(record.speakers, r.u.speaker)}</span>}
                        <span className="num small dim">{clock(r.u.start_ms)}</span>
                      </div>
                    )}
                    <div className="words">
                      <p>{r.u.text}</p>
                      {r.u.translated && <p className="translated">{r.u.translated}</p>}
                    </div>
                  </div>
                );
              })}
            </section>
          ))}
          {going && (voice.waiting > 0 || (state === "on" && (voice.on || !rows.length))) && (
            <p className="state busy dim">{voice.on || voice.waiting ? "받아쓰는 중" : "듣는 중"}</p>
          )}
        </div>

        <aside className="note">
          <div className="tabs" role="tablist">
            {(
              [
                ["memo", "메모"],
                ["points", "요점"],
                ["ask", "묻기"],
              ] as const
            ).map(([key, name]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={side === key}
                disabled={(key === "points" && !passages.length) || (key === "ask" && said.length < 3)}
                onClick={() => setSide(key)}
              >
                {name}
              </button>
            ))}
          </div>
          <div className="sheet" hidden={side !== "memo"}>
            {notes
              .filter((n) => n.kind === "memo")
              .map((n) => (
                <p key={n.id} className="memo">
                  {n.text}
                </p>
              ))}
            <div className="composer">
              <form onSubmit={addMemo}>
                <textarea
                  aria-label="메모"
                  placeholder="메모"
                  rows={1}
                  maxLength={2000}
                  value={memo}
                  onChange={(e) => setMemo(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) addMemo(e);
                  }}
                />
                <button className="btn icon" aria-label="메모 넣기" disabled={!memo.trim()}>
                  <Icon name="send" />
                </button>
              </form>
            </div>
          </div>
          <ol className="sheet points nav" hidden={side !== "points"}>
            {passages.map((p) => (
              <li key={p.id}>
                <button type="button" onClick={() => reach(`p${p.id}`)}>
                  <span>{p.title}</span>
                  <span className="num small">{clock(p.start_ms)}</span>
                </button>
              </li>
            ))}
          </ol>
          <div className="sheet" hidden={side !== "ask"}>
            <AskBox ideas={ideas(record.form.id)} answers={answers} onAsk={ask} onPick={pick} />
          </div>
        </aside>
      </div>

      <footer className="deck" data-state={state}>
        <p className={state === "on" ? "state fail live" : "state"} role="status">
          {status}
        </p>
        <span className="num" role="timer" aria-label="녹음 시간">
          {clock(ms)}
        </span>
        <Wave ref={wave} on={state === "on"} />
        {going && (
          <button type="button" className="btn icon" aria-label="중요 표시" title="중요 표시 (M)" onClick={() => note("flag", "")}>
            <Icon name="flag" />
          </button>
        )}
        {state === "on" && (
          <button type="button" className="btn icon" aria-label="잠시 멈춤" title="잠시 멈춤" onClick={pause}>
            <Icon name="pause" />
          </button>
        )}
        {(state === "paused" || state === "off") && (
          <button type="button" className="btn" disabled={opening} onClick={state === "off" ? () => begin() : resume}>
            이어서 녹음
          </button>
        )}
        <button type="button" className="btn main-action" disabled={state === "ending"} onClick={() => setEnding(true)}>
          녹음 끝내기
        </button>
      </footer>

      {cover === "stage" && (
        <Stage said={said} status={status} two={!!record.other_language} onClose={() => setCover("")} />
      )}
      {cover === "curtain" && (
        <div className="curtain empty" role="dialog" aria-modal="true" aria-label="화면을 가렸습니다">
          <p className={state === "on" ? "state fail live" : "state"}>{status}</p>
          <span className="num" data-check="skip">
            {clock(ms)}
          </span>
          {lost && <p className="error">서버와 연결이 끊겼습니다. 녹음은 계속됩니다</p>}
          <button type="button" className="btn" autoFocus onClick={() => setCover("")}>
            다시 보기
          </button>
        </div>
      )}
      {ending && <Dialog title="녹음을 끝낼까요?" submit="녹음 끝내기" cancel="계속하기" onSubmit={finish} onClose={() => setEnding(false)} />}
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
      <header className="bar">
        <p className="state fail live">{status}</p>
        <button type="button" className="btn icon push" aria-label="작게 보기" autoFocus onClick={onClose}>
          <Icon name="close" />
        </button>
      </header>
      <div role="log" data-check="skip">
        {said.slice(-3).map((u) => (
          <div key={u.id}>
            <p>{u.text}</p>
            {two && <p className="translated">{u.translated || " "}</p>}
          </div>
        ))}
      </div>
    </div>
  );
}

export function MarginNote({ note, onDelete }: { note: Note; onDelete?: () => void }) {
  return (
    <div className="margin-note">
      <p>
        {note.kind === "flag" ? "중요 표시" : note.text} <span className="num small dim">{clock(note.at_ms)}</span>
      </p>
      {onDelete && (
        <button type="button" className="btn icon" aria-label={note.kind === "flag" ? "중요 표시 지우기" : "메모 지우기"} onClick={onDelete}>
          <Icon name="close" />
        </button>
      )}
    </div>
  );
}
