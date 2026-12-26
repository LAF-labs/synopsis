import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { useHere } from "../App";
import { ApiError, api } from "../api";
import { clock, length, moment, speakerColor, speakerName } from "../format";
import { Bar } from "../parts/Bar";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { Menu } from "../parts/Menu";
import { letter } from "../parts/letter";
import { useShelf } from "../parts/Shell";
import { fail, say } from "../parts/toast";
import type { Reading } from "../parts/Passage";
import { AskBox, ideas } from "../record/Ask";
import { NoteSheet, Papers } from "../record/NoteSheet";
import { Player } from "../record/Player";
import { TalkSheet } from "../record/TalkSheet";
import { MoveDialog } from "../record/Move";
import { AgainDialog, ContinueDialog, ExportDialog, FolderDialog, PaperDialog, People, ReplaceDialog, RewriteDialog } from "../record/dialogs";
import { Link, MOVED, go } from "../router";
import type { RecordData, Utterance } from "../types";
import { useWide } from "../parts/useWide";
import { RecordingPage } from "./Recording";

export function RecordPage({ id }: { id: string }) {
  const [record, setRecord] = useState<RecordData | null>(null);
  const [problem, setProblem] = useState("");
  const load = useCallback(
    () =>
      api.get<RecordData>(`/records/${id}`).then(setRecord, (e: ApiError) => {
        setProblem(e.message);
      }),
    [id],
  );
  useEffect(() => void load(), [load]);
  useEffect(() => {
    document.title = record ? `${record.title} - Synopsis` : "Synopsis";
    return () => {
      document.title = "Synopsis";
    };
  }, [record?.title, record]);

  if (record && record.access === "own" && ["recording", "paused", "new"].includes(record.status) && record.audio !== "deleted")
    return <RecordingPage record={record} onDone={load} />;
  if (problem && !record)
    return (
      <main className="main">
        <Bar title="" back="/" />
        <div className="empty">
          <p>{problem}</p>
        </div>
      </main>
    );
  if (!record) return <Opening />;
  if (record.status === "ready" || record.utterances.length || record.items.length) return <Opened record={record} load={load} />;
  return <Working record={record} load={load} />;
}

/** The page in outline while it is fetched, so that nothing jumps when it arrives. */
function Opening() {
  return (
    <main className="main" aria-busy="true">
      <Bar title="" back="/" />
      <div className="read" aria-hidden="true">
        {[30, 90, 62, 48].map((w) => (
          <div key={w} className="bone" style={{ width: `${w}%` }} />
        ))}
      </div>
    </main>
  );
}

const STEPS = [
  ["decode", "소리 고르기"],
  ["speakers", "화자 나누기"],
  ["words", "받아쓰기"],
  ["save", "음성 저장"],
  ["translate", "번역"],
  ["note", "정리"],
] as const;

interface Progress {
  status: string;
  step: string;
  progress: number;
  ahead: number;
  pending: string[];
}

/** How far the work on a talk that is already on the screen has come. */
function Along({ record, now }: { record: RecordData; now: Progress | null }) {
  const { step, progress, ahead } = now ?? { ...record, ahead: 0 };
  if (record.status !== "working") return null;
  const name = STEPS.find(([key]) => key === step)?.[1];
  return (
    <div className="notice" role="status">
      <p className="state busy">
        {name ?? (ahead > 0 ? `앞에 ${ahead}개` : "곧 시작")}
        {name && progress > 0 && <span className="num dim">{Math.round(progress * 100)}%</span>}
      </p>
    </div>
  );
}

function useProgress(record: RecordData, load: () => void): Progress | null {
  const [now, setNow] = useState<Progress | null>(null);
  const working = record.status === "working" || record.status === "recording" || record.status === "paused";
  const note = (step: string) => ["note", "note_queued", "translate"].includes(step);
  const pending = record.pending.join();
  const [shown, setShown] = useState(note(record.step));
  useEffect(() => {
    if (!working && !pending) return;
    const timer = setInterval(async () => {
      const p = await api.get<Progress>(`/records/${record.id}/status`).catch(() => null);
      if (!p) return;
      setNow(p);
      // The transcript is ready before the note: show it as soon as it is there.
      if (p.status !== record.status || (note(p.step) && !shown) || p.pending.join() !== pending) {
        setShown(note(p.step));
        load();
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [record.id, record.status, working, pending, shown, load]);
  return now;
}

function Working({ record, load }: { record: RecordData; load: () => void }) {
  const now = useProgress(record, load) ?? { ...record, ahead: 0 };
  const own = record.access === "own";
  const [again, setAgain] = useState(false);
  const trash = () => api.delete(`/records/${record.id}`).then(() => go("/"), fail);
  const act = (work: Promise<unknown>) =>
    work.then(
      () => (load(), true),
      (e) => (fail(e), false),
    );
  const page = (body: ReactNode, actions?: ReactNode) => (
    <main className="main">
      <Bar title={record.title} back="/">
        {actions}
      </Bar>
      {body}
    </main>
  );
  if (record.status === "failed")
    return page(
      <div className="empty">
        <p className="state fail">받아쓰지 못했습니다. {record.error}</p>
        {own && record.audio !== "deleted" && (
          <button type="button" className="btn main-action" onClick={() => setAgain(true)}>
            다시 받아쓰기
          </button>
        )}
        {again && <AgainDialog record={record} act={act} onClose={() => setAgain(false)} />}
      </div>,
      own && (
        <Menu label={<Icon name="more" />} name="더 보기">
          <button type="button" className="danger" onClick={trash}>
            휴지통에 넣기
          </button>
        </Menu>
      ),
    );
  if (record.status !== "working")
    return page(
      <div className="empty">
        <p className="state busy">{record.owner_name}님이 녹음 중</p>
      </div>,
    );
  const steps = STEPS.filter(([key]) => key !== "translate" || record.other_language);
  const at = steps.findIndex(([key]) => key === now.step);
  return page(
    <div className="empty" aria-live="polite">
      <ol className="steps">
        {steps.map(([key, name], i) => (
          <li key={key} className={i === at ? "state busy" : "dim"}>
            {i < at && <Icon name="check" />}
            {name}
            <span className="num dim">{i === at && now.progress > 0 && `${Math.round(now.progress * 100)}%`}</span>
          </li>
        ))}
      </ol>
      {now.step === "queued" && now.ahead > 0 && <p className="dim">앞에 {now.ahead}개</p>}
    </div>,
  );
}

/** The last utterance that began before this moment. */
function under(all: Utterance[], ms: number): number {
  let low = 0;
  let high = all.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if ((all[middle]?.start_ms ?? 0) <= ms + 50) low = middle + 1;
    else high = middle;
  }
  return all[low - 1]?.id ?? -1;
}

type Window = "" | "export" | "move" | "share" | "folder" | "paper" | "rewrite" | "again" | "continue" | "replace" | "audio";

function Opened({ record, load }: { record: RecordData; load: () => Promise<void> }) {
  const { user } = useHere();
  const { reload } = useShelf();
  const wide = useWide(1001);
  const [open, setOpen] = useState<Window>("");
  const [tab, setTab] = useState<"note" | "talk" | "ask">("note");
  const [lit, setLit] = useState<Set<number>>(new Set()); // utterances
  const [litItems, setLitItems] = useState<Set<number>>(new Set());
  const [sheet, setSheet] = useState(0);
  const [reading, setReading] = useState<Reading>("all");
  const [slip, setSlip] = useState(false);
  const [playing, setPlaying] = useState(-1); // the utterance under the needle
  const position = useRef(0);
  const audio = useRef<HTMLAudioElement>(null);
  const now = useProgress(record, load);
  const own = record.access === "own";
  const words = record.access !== "note"; // or only what was written about them
  const locked = record.access === "view" || !words || !["ready", "failed"].includes(record.status);
  const base = `/records/${record.id}`;

  const act = async (work: Promise<unknown>, done?: string) => {
    try {
      await work;
      await load();
      if (done) say(done);
      return true;
    } catch (e) {
      fail(e);
      return false;
    }
  };

  const utterances = useRef(record.utterances);
  utterances.current = record.utterances;
  useEffect(() => {
    let frame = 0;
    const tick = () => {
      const a = audio.current;
      if (a) position.current = a.currentTime * 1000;
      setPlaying(position.current ? under(utterances.current, position.current) : -1);
      frame = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(frame);
  }, []);
  const seek = (ms: number, play = false) => {
    position.current = ms;
    const a = audio.current;
    if (!a) return;
    a.currentTime = ms / 1000;
    if (play) void a.play().catch(() => {});
  };
  // While listening, the transcript follows, unless the reader is scrolling.
  const scrolled = useRef(0);
  useEffect(() => {
    if (playing < 0 || audio.current?.paused !== false || Date.now() - scrolled.current < 5000) return;
    document.getElementById(`u${playing}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [playing]);

  const show = (element: string) =>
    requestAnimationFrame(() => document.getElementById(element)?.scrollIntoView({ block: "center", behavior: "smooth" }));
  /** From a written line to the words behind it. The sound waits there, but does not start by itself. */
  const pick = (cites: number[], item?: number) => {
    if ((item !== undefined && litItems.has(item)) || !cites.length) {
      if (!cites.length && words) say("근거가 되는 말이 없습니다");
      setLit(new Set());
      setLitItems(new Set());
      setSlip(false);
    } else choose(cites, item);
  };
  const choose = (cites: number[], item?: number) => {
    setReading("all");
    setLit(new Set(cites));
    setLitItems(new Set(item === undefined ? [] : [item]));
    setSlip(true);
    const first = record.utterances.find((u) => cites.includes(u.id));
    if (first) {
      if (audio.current?.paused ?? true) seek(first.start_ms);
      show(`u${first.id}`);
    }
  };
  const showCiting = (utterance: number) => {
    const items = record.items.filter((i) => i.cites.includes(utterance));
    setLitItems(new Set(items.map((i) => i.id)));
    setLit(new Set([utterance]));
    setSlip(false);
    setTab("note");
    if (items[0] && !items.some((i) => i.sheet === sheet)) setSheet(items[0].sheet);
    if (items[0]) show(`i${items[0].id}`);
  };
  useEffect(() => {
    const look = () => {
      const wanted = Number(location.hash.match(/^#u(\d+)$/)?.[1]);
      if (!wanted) return;
      setTab("talk");
      setReading("all");
      setLit(new Set([wanted]));
      show(`u${wanted}`);
    };
    look();
    window.addEventListener(MOVED, look); // another hit in the same talk
    return () => window.removeEventListener(MOVED, look);
  }, []);

  const lines = record.items.filter((i) => i.sheet === sheet);
  const order = record.sheets.find((s) => s.id === sheet)?.form ?? record.form;
  const inOrder = order.sections.flatMap((s) => lines.filter((i) => i.section === s.key));
  const keys = useRef((_: KeyboardEvent) => {});
  keys.current = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]")) return;
    if ((e.target as HTMLElement).closest("input:not([type=checkbox]), textarea, select")) return;
    const key = letter(e);
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      if (!words || (e.target as HTMLElement).closest("[role=tablist]")) return;
      const by = e.key === "ArrowLeft" ? -5000 : 5000;
      seek(Math.min(record.duration_ms, Math.max(0, position.current + by)));
    } else if (key === "j" || key === "k") {
      const has = (i: { id: number }) => litItems.has(i.id);
      const at = key === "j" ? inOrder.findLastIndex(has) : inOrder.findIndex(has);
      const next = inOrder[at < 0 ? 0 : at + (key === "j" ? 1 : -1)];
      if (!next) return;
      setTab("note");
      if (next.cites.length && words) choose(next.cites, next.id);
      else {
        setLit(new Set());
        setLitItems(new Set([next.id]));
      }
      show(`i${next.id}`);
    } else if (key === "x") {
      if (asking || (!wide && tab !== "note")) return; // only what is on the screen can be signed off
      const line = lines.find((i) => litItems.has(i.id));
      if (!line || locked) return;
      void act(api.patch(`${base}/items/${line.id}`, { checked: !line.checked_at }));
    } else return;
    e.preventDefault();
  };
  useEffect(() => {
    const press = (e: KeyboardEvent) => keys.current(e);
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, []);

  const askable = words && record.status === "ready" && record.utterances.length > 0;
  const asking = tab === "ask" && askable;
  const cited = record.utterances.filter((u) => lit.has(u.id));
  const menu = (name: string, to: Window) => (
    <button type="button" onClick={() => setOpen(to)}>
      {name}
    </button>
  );
  const close = () => setOpen("");
  const notice = (look: "look" | "fail", text: string, action?: string, onAction?: () => void) => (
    <div className="notice">
      <p className={`state ${look}`}>{text}</p>
      {action && (
        <button type="button" className="btn" onClick={onAction}>
          {action}
        </button>
      )}
    </div>
  );
  return (
    <main className="main record">
      <Bar back="/" title={<Title key={record.title} title={record.title} locked={locked} onSave={(title) => act(api.patch(base, { title }))} />}>
        {own && wide && (
          <button type="button" className="btn" onClick={() => setOpen("share")}>
            공유
          </button>
        )}
        <Menu label={<Icon name="more" />} name="더 보기">
          {own && !wide && menu("공유", "share")}
          {own && record.status === "ready" && record.audio === "kept" && menu("이어서 녹음하기", "continue")}
          {!locked && !wide && menu("문서 만들기", "paper")}
          {own && menu("폴더에 넣기", "folder")}
          {!locked && menu("낱말 한꺼번에 바꾸기", "replace")}
          {!locked && !record.joined_ms && menu("다시 정리", "rewrite")}
          {own && !locked && !record.joined_ms && record.audio === "kept" && menu("다시 받아쓰기", "again")}
          {record.status !== "working" && menu("다른 프로그램으로 옮기기", "move")}
          <button type="button" onClick={() => window.print()}>
            인쇄
          </button>
          {own && !locked && (
            <>
              {record.audio === "kept" && menu("음성만 지우기", "audio")}
              <button
                type="button"
                className="danger"
                onClick={() =>
                  api.delete(base).then(() => {
                    go("/");
                    say("휴지통에 넣었습니다", () => {
                      void api.post(`${base}/restore`).then(() => go(`/record/${record.id}`), fail);
                    });
                  }, fail)
                }
              >
                휴지통에 넣기
              </button>
            </>
          )}
        </Menu>
        <button type="button" className="btn main-action" disabled={record.status === "working"} onClick={() => setOpen("export")}>
          내보내기
        </button>
      </Bar>
      <Along record={record} now={now} />
      {(record.status === "recording" || record.status === "paused") && notice("look", `${record.owner_name}님이 이어서 녹음하고 있습니다`)}
      {record.status === "failed" &&
        notice(
          "fail",
          `${record.joined_ms ? "이어서 녹음한 부분을 받아쓰지 못했습니다." : "다시 받아쓰지 못했습니다."} ${record.error}`,
          own && record.audio === "kept" ? "다시 시도" : undefined,
          () => (record.joined_ms ? void act(api.post(`${base}/transcribe`, {})) : setOpen("again")),
        )}
      {record.error &&
        record.status === "ready" &&
        notice("fail", `정리를 만들지 못했습니다. ${record.error}`, locked ? undefined : "다시 정리", () => void act(api.post(`${base}/write`, {})))}
      {!!record.stale &&
        !record.error &&
        record.status === "ready" &&
        notice("look", "원문을 고치기 전에 쓴 정리입니다", locked ? undefined : "다시 정리", () => setOpen("rewrite"))}
      {!!record.noisy && record.status === "ready" && notice("look", "주변 소리가 커서 잘못 받아쓴 말이 많을 수 있습니다")}
      {words && !wide && (
        <div className="tabs under" role="tablist">
          {(
            [
              ["note", "정리"],
              ["talk", "원문"],
              ["ask", "묻기"],
            ] as const
          ).map(([t, name]) => (
            <button key={t} type="button" role="tab" aria-selected={tab === t} disabled={t === "ask" && !askable} onClick={() => (setTab(t), setSlip(false))}>
              {name}
            </button>
          ))}
        </div>
      )}
      <div className={words ? "duo" : "duo alone"}>
        {words && (
          <section
            className="talk"
            aria-label="원문"
            onWheel={() => (scrolled.current = Date.now())}
            onTouchMove={() => (scrolled.current = Date.now())}
            data-off={tab !== "talk" || undefined}
          >
            <TalkSheet
              {...{ record, locked, lit, playing, reading, act }}
              onReading={setReading}
              onPick={pick}
              onPlay={(ms) => seek(ms, true)}
              onCited={showCiting}
            />
          </section>
        )}
        <section className="note" aria-label={asking ? "묻기" : "정리"} data-off={tab === "talk" || undefined}>
          {(wide || (!asking && record.sheets.length > 0)) && (
            <Papers
              {...{ record, locked, sheet, act }}
              asking={asking}
              askable={askable && wide}
              onSheet={(id) => {
                setSheet(id);
                setTab("note");
              }}
              onAsk={() => setTab(asking ? "note" : "ask")}
              onNew={() => setOpen("paper")}
            />
          )}
          {/* Both stay, so that nothing half written is lost by looking at the other */}
          <div className="sheet" hidden={asking}>
            <p className="facts small dim">
              <span>{moment(record.recorded_at)}</span>
              <span>{length(record.duration_ms)}</span>
              {record.owner_name !== user.name && <span>{record.owner_name}</span>}
              {record.folders.map((f) => (
                <Link key={f.id} href={`/folder/${f.id}`} className="tag">
                  {f.name}
                </Link>
              ))}
            </p>
            <NoteSheet {...{ record, locked, sheet, act }} lit={litItems} onPick={pick} onPlay={words && record.audio === "kept" ? (ms) => seek(ms, true) : undefined} />
          </div>
          {askable && (
            <div className="sheet" hidden={!asking}>
              <AskBox
                ideas={ideas(record.form.id)}
                answers={record.questions}
                onAsk={(question) => act(api.post(`${base}/ask`, { question }))}
                onPick={pick}
                onDelete={locked ? undefined : (q) => act(api.delete(`${base}/questions/${q}`))}
              />
            </div>
          )}
        </section>
      </div>
      {slip && !wide && tab !== "talk" && cited.length > 0 && (
        <aside className="slip" aria-label="근거가 된 말">
          <button
            type="button"
            className="text"
            aria-label="원문에서 보기"
            onClick={() => {
              setTab("talk");
              setSlip(false);
              show(`u${cited[0]?.id}`);
            }}
          >
            {cited.map((u) => (
              <span key={u.id}>
                <span style={{ color: speakerColor(u.speaker) }}>{speakerName(record.speakers, u.speaker)}</span> {u.text}
              </span>
            ))}
          </button>
          {record.audio === "kept" && (
            <button type="button" className="btn icon" aria-label={`${clock(cited[0]?.start_ms ?? 0)}부터 듣기`} onClick={() => seek(cited[0]?.start_ms ?? 0, true)}>
              <Icon name="play" />
            </button>
          )}
          <button type="button" className="btn icon" aria-label="닫기" onClick={() => setSlip(false)}>
            <Icon name="close" />
          </button>
        </aside>
      )}
      {words && (
        <Player
          record={record}
          lit={lit}
          audio={audio}
          position={position}
          onSeek={(ms) => {
            seek(ms);
            show(`u${under(record.utterances, ms)}`);
          }}
        />
      )}
      {open === "export" && <ExportDialog record={record} sheet={sheet} onClose={close} />}
      {open === "move" && <MoveDialog record={record} sheet={sheet} onClose={close} />}
      {open === "folder" && (
        <FolderDialog
          {...{ record, act }}
          onClose={() => {
            close();
            reload();
          }}
        />
      )}
      {open === "paper" && <PaperDialog {...{ record, act }} onMade={setSheet} onClose={close} />}
      {open === "share" && (
        <Dialog title="공유" onClose={close}>
          <People path={`${base}/shares`} />
        </Dialog>
      )}
      {open === "rewrite" && <RewriteDialog {...{ record, act }} onClose={close} />}
      {open === "again" && <AgainDialog {...{ record, act }} onClose={close} />}
      {open === "continue" && <ContinueDialog {...{ record, act }} onClose={close} />}
      {open === "replace" && <ReplaceDialog {...{ record, act }} onClose={close} />}
      {open === "audio" && (
        <Dialog
          title="음성만 지울까요?"
          danger
          submit="음성 지우기"
          onSubmit={async () => {
            if (await act(api.delete(`${base}/audio`), "음성을 지웠습니다")) close();
          }}
          onClose={close}
        >
          {!!record.joined_ms && <p>이어서 녹음한 부분은 아직 받아쓰지 못했습니다. 음성을 지우면 그 부분은 없어집니다.</p>}
          <p>되돌릴 수 없고, 다시 받아쓰기도 할 수 없습니다. 원문과 정리는 남습니다.</p>
        </Dialog>
      )}
    </main>
  );
}

function Title({ title, locked, onSave }: { title: string; locked: boolean; onSave: (title: string) => void }) {
  const [now, setNow] = useState(title);
  const save = () => {
    const clean = now.trim();
    if (clean && clean !== title) onSave(clean);
    else setNow(title);
  };
  return (
    <input
      className="titled"
      aria-label="제목"
      maxLength={120}
      readOnly={locked}
      value={now}
      onChange={(e) => setNow(e.target.value)}
      onBlur={save}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !e.nativeEvent.isComposing) e.currentTarget.blur();
        if (e.key === "Escape") setNow(title);
      }}
    />
  );
}
