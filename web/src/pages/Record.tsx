import { useCallback, useEffect, useRef, useState } from "react";
import { Top, useHere } from "../App";
import { ApiError, api } from "../api";
import { clock, length, moment, speakerColor, speakerName } from "../format";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { Menu } from "../parts/Menu";
import { fail, say } from "../parts/toast";
import type { Reading } from "../parts/Passage";
import { NoteSheet } from "../record/NoteSheet";
import { Player } from "../record/Player";
import { TalkSheet } from "../record/TalkSheet";
import { MoveDialog } from "../record/Move";
import { AgainDialog, ContinueDialog, ExportDialog, FolderDialog, PaperDialog, ReplaceDialog, RewriteDialog, ShareDialog } from "../record/dialogs";
import { Link, go } from "../router";
import type { RecordData, Utterance } from "../types";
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
  return (
    <>
      <Top at="record" />
      {problem && !record ? (
        <main className="wrap slim">
          <div className="empty">
            <p>{problem}</p>
            <Link href="/" className="btn">
              기록으로 돌아가기
            </Link>
          </div>
        </main>
      ) : !record ? (
        <main className="wrap" aria-busy="true" />
      ) : record.status === "ready" || record.utterances.length || record.items.length ? (
        <Opened record={record} load={load} />
      ) : (
        <Working record={record} load={load} />
      )}
    </>
  );
}

const STEPS = [
  ["decode", "소리 고르기"],
  ["speakers", "누가 말했는지 나누기"],
  ["words", "받아쓰기"],
  ["save", "음성을 잠가서 저장하기"],
  ["translate", "번역하기"],
  ["note", "양식에 맞춰 정리하기"],
] as const;

interface Progress {
  status: string;
  step: string;
  progress: number;
  ahead: number;
  pending: string[];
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
  if (record.status === "failed")
    return (
      <main className="working">
        <h1>받아쓰지 못했습니다</h1>
        <p>{record.error}</p>
        {own && (
          <div className="row">
            {record.audio !== "deleted" && (
              <button type="button" className="btn" onClick={() => setAgain(true)}>
                다시 받아쓰기
              </button>
            )}
            <button type="button" className="btn plain" onClick={trash}>
              휴지통에 넣기
            </button>
          </div>
        )}
        {again && <AgainDialog record={record} act={act} onClose={() => setAgain(false)} />}
      </main>
    );
  if (record.status !== "working")
    return (
      <main className="working">
        <h1>{record.title}</h1>
        <p>{record.owner_name}님이 녹음하고 있습니다. 끝나면 여기에 나옵니다.</p>
      </main>
    );
  const steps = STEPS.filter(([key]) => key !== "translate" || record.other_language);
  const at = steps.findIndex(([key]) => key === now.step);
  return (
    <main className="working" aria-live="polite">
      <h1>{record.title}</h1>
      <p>
        {now.step === "queued"
          ? now.ahead > 0
            ? `앞에 ${now.ahead}개가 있습니다. 차례가 되면 저절로 시작합니다.`
            : "곧 시작합니다."
          : `${length(record.duration_ms)} 분량을 처리하고 있습니다. 이 창을 닫아도 계속됩니다.`}
      </p>
      <ol>
        {steps.map(([key, name], i) => (
          <li key={key} data-now={i === at || undefined} data-done={i < at || undefined}>
            <span>{i < at && <Icon name="check" size={18} />}</span>
            {name}
            <span className="num">{i === at && now.progress > 0 && `${Math.round(now.progress * 100)}%`}</span>
          </li>
        ))}
      </ol>
      <Link href="/" className="btn plain">
        기록 목록으로
      </Link>
    </main>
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
  const [open, setOpen] = useState<Window>("");
  const [tab, setTab] = useState<"note" | "talk">("note");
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
    const same = item !== undefined ? litItems.has(item) : false;
    if (same || !cites.length) {
      if (!cites.length && words) say("근거가 되는 말이 없는 줄입니다");
      setLit(new Set());
      setLitItems(new Set());
      setSlip(false);
      return;
    }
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
    const wanted = Number(location.hash.match(/^#u(\d+)$/)?.[1]);
    if (!wanted) return;
    setTab("talk");
    setLit(new Set([wanted]));
    show(`u${wanted}`);
  }, []);

  const cited = record.utterances.filter((u) => lit.has(u.id));
  const menu = (name: string, to: Window) => (
    <button type="button" onClick={() => setOpen(to)}>
      {name}
    </button>
  );
  const close = () => setOpen("");
  return (
    <main className="record">
      <div className="head">
        <div className="titlebox">
          <Title key={record.title} title={record.title} locked={locked} onSave={(title) => act(api.patch(base, { title }))} />
          <p className="quiet small">
            {[record.form.name, moment(record.recorded_at), length(record.duration_ms), record.owner_name !== user.name && `${record.owner_name}의 기록`]
              .filter(Boolean)
              .join(", ")}
            {record.folders.map((f) => (
              <Link key={f.id} href={`/folder/${f.id}`} className="tag">
                {f.name}
              </Link>
            ))}
          </p>
        </div>
        <div className="row actions">
          <button type="button" className="btn small" disabled={record.status === "working"} onClick={() => setOpen("export")}>
            내보내기
          </button>
          {own && (
            <button type="button" className="btn plain small" onClick={() => setOpen("share")}>
              공유
            </button>
          )}
          <Menu label={<Icon name="more" />} name="더 보기">
            {own && record.status === "ready" && record.audio === "kept" && menu("이어서 녹음하기", "continue")}
            {own && menu("폴더에 넣기", "folder")}
            {!locked && menu("낱말 한꺼번에 바꾸기", "replace")}
            {!locked && !record.joined_ms && menu("다시 정리하거나 양식 바꾸기", "rewrite")}
            {own && !locked && !record.joined_ms && record.audio === "kept" && menu("다시 받아쓰기", "again")}
            {record.status !== "working" && menu("다른 프로그램으로 옮기기", "move")}
            <button type="button" onClick={() => window.print()}>
              인쇄
            </button>
            {own && !locked && (
              <>
                <hr />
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
        </div>
      </div>
      <div className="notices">
        {(record.status === "recording" || record.status === "paused") && (
          <div className="notice">
            <p>{record.owner_name}님이 이어서 녹음하고 있습니다. 끝나면 여기에 더해집니다.</p>
          </div>
        )}
        {record.status === "failed" && (
          <div className="notice bad">
            <p>{record.joined_ms ? "이어서 녹음한 부분을 받아쓰지 못했습니다." : "다시 받아쓰지 못했습니다."} {record.error}</p>
            {own && record.audio === "kept" && (
              <button type="button" className="btn small" onClick={() => (record.joined_ms ? act(api.post(`${base}/transcribe`, {})) : setOpen("again"))}>
                다시 시도
              </button>
            )}
          </div>
        )}
        {record.error && record.status === "ready" && (
          <div className="notice bad">
            <p>정리를 만들지 못했습니다. {record.error}</p>
            {!locked && (
              <button type="button" className="btn small" onClick={() => act(api.post(`${base}/write`, {}))}>
                다시 정리
              </button>
            )}
          </div>
        )}
        {!!record.stale && !record.error && record.status === "ready" && (
          <div className="notice">
            <p>원문을 고쳤습니다. 아래 정리는 고치기 전 원문으로 쓴 것입니다.</p>
            {!locked && (
              <button type="button" className="btn plain small" onClick={() => setOpen("rewrite")}>
                다시 정리
              </button>
            )}
          </div>
        )}
        {!!record.noisy && record.status === "ready" && (
          <div className="notice">
            <p>
              말소리가 주변 소리에 묻혀 잘못 받아쓴 말이 많을 수 있습니다.{" "}
              {words && record.audio === "kept" ? "중요한 줄은 눌러서 소리로 확인해 주세요." : "중요한 내용은 함께 있던 사람에게 확인해 주세요."}
            </p>
          </div>
        )}
      </div>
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
      {words && (
      <div className="tabs" role="tablist">
        {(["note", "talk"] as const).map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
            {t === "note" ? "정리" : "원문"}
          </button>
        ))}
      </div>
      )}
      <div className={words ? "spread" : "spread alone"}>
        <section className="note" aria-label="정리" data-off={tab !== "note" || undefined}>
          <NoteSheet {...{ record, locked, sheet, act }} onSheet={setSheet} onNew={() => setOpen("paper")} lit={litItems} onPick={pick} />
          {now?.step === "note_queued" && now.ahead > 0 && <p className="quiet small">앞에 {now.ahead}개가 있습니다.</p>}
        </section>
        {words && (
        <section className="talk" aria-label="원문" onWheel={() => (scrolled.current = Date.now())} onTouchMove={() => (scrolled.current = Date.now())} data-off={tab !== "talk" || undefined}>
          <TalkSheet
            {...{ record, locked, lit, playing, reading, act }}
            onReading={setReading}
            onPick={pick}
            onPlay={(ms) => seek(ms, true)}
            onCited={showCiting}
          />
        </section>
        )}
      </div>
      {slip && tab === "note" && cited.length > 0 && (
        <aside className="slip" aria-label="근거가 된 말">
          {cited.map((u) => (
            <p key={u.id} className="said">
              <b style={{ color: speakerColor(u.speaker) }}>{speakerName(record.speakers, u.speaker)}</b> {u.text}
            </p>
          ))}
          <div className="row">
            {record.audio === "kept" && (
              <button type="button" className="btn small" onClick={() => seek(cited[0]?.start_ms ?? 0, true)}>
                <Icon name="play" size={16} /> {clock(cited[0]?.start_ms ?? 0)}부터 듣기
              </button>
            )}
            <button
              type="button"
              className="btn plain small"
              onClick={() => {
                setTab("talk");
                show(`u${cited[0]?.id}`);
              }}
            >
              원문에서 보기
            </button>
            <button type="button" className="btn bare small" onClick={() => setSlip(false)}>
              닫기
            </button>
          </div>
        </aside>
      )}
      {open === "export" && <ExportDialog record={record} sheet={sheet} onClose={close} />}
      {open === "move" && <MoveDialog record={record} sheet={sheet} onClose={close} />}
      {open === "folder" && <FolderDialog {...{ record, act }} onClose={close} />}
      {open === "paper" && <PaperDialog {...{ record, act }} onMade={setSheet} onClose={close} />}
      {open === "share" && <ShareDialog record={record} onClose={close} />}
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
          <p>원문과 정리는 남습니다. 음성은 되돌릴 수 없고, 다시 받아쓰기도 할 수 없습니다.</p>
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
    <h1>
      <input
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
    </h1>
  );
}
