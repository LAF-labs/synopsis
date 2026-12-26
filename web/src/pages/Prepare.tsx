import { useEffect, useRef, useState } from "react";
import { useHere } from "../App";
import { ApiError, api, upload } from "../api";
import { day, size } from "../format";
import { Bar, Choice } from "../parts/Bar";
import { useShelf } from "../parts/Shell";
import { Told, consent } from "../parts/Told";
import { fail, say } from "../parts/toast";
import { hand } from "../recorder/handoff";
import { type Source, listen, microphones } from "../recorder/microphone";
import { Room } from "../recorder/room";
import { go } from "../router";
import type { Entry, Folder } from "../types";

const SOUND = ".mp3,.m4a,.wav,.flac,.ogg,.opus,.webm,.mp4,.mov,.aac,.wma,.amr,.3gp,audio/*,video/*";

const PAPERS = ".pdf,.docx,.hwpx,.txt,.md";
const PAPER_SIZE = 20 * 1024 * 1024;
const ROOM = 3000; // letters of context

/** Adds a line as far as there is room, without leaving half of a letter such as an emoji at the end. */
const add = (old: string, more: string) => `${old}${old && "\n"}${more}`.slice(0, ROOM).replace(/[\ud800-\udbff]$/, "");

export function PreparePage({ templateId }: { templateId: string }) {
  const { settings } = useHere();
  const { forms } = useShelf();
  const [chosen, setChosen] = useState(templateId || (localStorage.getItem("synopsis.form") ?? ""));
  const form = forms.find((f) => f.id === chosen) ?? forms[0];
  const [title, setTitle] = useState("");
  const [context, setContext] = useState("");
  const [reading, setReading] = useState(false); // a paper
  const [speakers, setSpeakers] = useState(0);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [folder, setFolder] = useState(() => new URLSearchParams(location.search).get("folder") ?? "");
  const [languages, setLanguages] = useState<Record<string, string>>({});
  const [language, setLanguage] = useState("");
  const [past, setPast] = useState<Entry[]>([]);
  const [told, setTold] = useState(false);
  const [asked, setAsked] = useState(false); // tried to start without telling people
  const [way, setWay] = useState<"record" | "file">("record");
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [withCall, setWithCall] = useState(false);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [device, setDevice] = useState("");
  const box = useRef<HTMLInputElement>(null);
  const mic = useMicTest(device);

  useEffect(() => {
    void microphones().then(setDevices);
  }, [mic.on]);

  useEffect(() => {
    api.get<Folder[]>("/folders").then((all) => setFolders(all.filter((f) => f.access === "own" || f.access === "edit")), fail);
    api.get<Record<string, string>>("/languages").then(setLanguages, fail);
  }, []);
  useEffect(() => {
    api.get<Entry[]>(`/records${folder ? `?folder=${folder}` : ""}`).then((all) => setPast(all.filter((r) => r.brief).slice(0, 30)), fail);
  }, [folder]);

  const latest = useRef(context); // the person may go on typing while a file is read
  latest.current = context;
  const put = (text: string) => {
    const all = add(latest.current, text);
    const cut = !all.endsWith(text);
    setContext(all);
    return cut;
  };

  const create = async (recordedAt?: number) => {
    const body = {
      template_id: form?.id,
      title,
      context,
      speakers,
      other_language: language,
      folder_id: into?.id ?? "",
      recorded_at: recordedAt,
      consent: consent(told),
    };
    return (await api.post<{ id: string }>("/records", body)).id;
  };
  const gone = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => void (gone.current = true);
  }, []);
  const start = async () => {
    if (settings.consent_required && !told) {
      setAsked(true);
      box.current?.focus();
      return;
    }
    setBusy(true);
    if (form) localStorage.setItem("synopsis.form", form.id); // most people hold the same kind of talk again
    if (reading) say("다 읽지 못한 파일은 넣지 않고 시작합니다."); // the talk does not wait for a paper
    try {
      if (way === "file" && file) {
        setProgress(0);
        const id = await create(file.lastModified / 1000);
        try {
          await upload(`/records/${id}/upload`, file, setProgress);
        } catch (e) {
          // Mostly the record is gone already. But if only the answer was lost, the file is in it.
          const { status } = await api.get<{ status: string }>(`/records/${id}/status`).catch(() => ({ status: "" }));
          if (status === "new") await api.delete(`/records/${id}`).catch(() => {});
          if (status === "" || status === "new") throw e;
        }
        go(`/record/${id}`);
      } else {
        await mic.stop();
        const source = await listen(device, withCall); // ask for the microphone before making a record
        if (gone.current) return void source.stop(); // it can take a while, and the person went elsewhere
        try {
          const id = await create();
          hand(id, source);
          go(`/record/${id}`);
        } catch (e) {
          void source.stop();
          throw e;
        }
      }
    } catch (e) {
      fail(e);
      setBusy(false);
      setProgress(null);
    }
  };

  const into = folders.find((f) => f.id === folder);
  const canShareCall = "getDisplayMedia" in (navigator.mediaDevices ?? {});
  return (
    <main className="main">
      <Bar title="새 기록" />
      <div className="body">
        <div className="form page">
          <Choice name="양식" value={form?.id ?? ""} options={forms.map((f) => [f.id, f.name] as const)} onChange={setChosen} />
          <Choice
            name="기록 방법"
            value={way}
            options={[
              ["record", "녹음"],
              ["file", "파일 올리기"],
            ]}
            onChange={setWay}
          />
          {way === "file" ? (
            <Drop file={file} onFile={setFile} />
          ) : (
            <div className="field">
              <label htmlFor="device">마이크</label>
              <div className="row">
                <select id="device" className="input" value={device} onChange={(e) => setDevice(e.target.value)}>
                  <option value="">기본 마이크</option>
                  {devices
                    .filter((d) => d.deviceId !== "default" && d.label)
                    .map((d) => (
                      <option key={d.deviceId} value={d.deviceId}>
                        {d.label}
                      </option>
                    ))}
                </select>
                <button type="button" className="btn" onClick={mic.on ? mic.stop : mic.start}>
                  {mic.on ? "그만" : "소리 확인"}
                </button>
              </div>
              {mic.on && (
                <>
                  <div className="meter" aria-hidden="true">
                    <i ref={mic.meter} style={{ transform: "scaleX(0)" }} />
                  </div>
                  <p role="status" className="state look" hidden={!mic.noisy}>
                    주변 소리가 큽니다. 마이크를 말하는 사람 가까이 두세요
                  </p>
                </>
              )}
            </div>
          )}
          <Told told={told} onTold={setTold} missed={asked} box={box} />
          <details>
            <summary>세부 설정</summary>
            <div className="form">
              <div className="field">
                <label htmlFor="title">제목</label>
                <input id="title" className="input" maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} />
              </div>
              {folders.length > 0 && (
                <div className="field">
                  <label htmlFor="folder">폴더</label>
                  <select id="folder" className="input" value={folder} onChange={(e) => setFolder(e.target.value)}>
                    <option value="">없음</option>
                    {folders.map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div className="pair">
                <div className="field">
                  <label htmlFor="speakers">말하는 사람 수</label>
                  <select id="speakers" className="input" value={speakers} onChange={(e) => setSpeakers(Number(e.target.value))}>
                    {[0, 1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
                      <option key={n} value={n}>
                        {n ? `${n}명` : "모름"}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="language">함께 쓰는 외국어</label>
                  <select id="language" className="input" value={language} onChange={(e) => setLanguage(e.target.value)}>
                    <option value="">없음</option>
                    {Object.entries(languages).map(([code, name]) => (
                      <option key={code} value={code}>
                        {name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              {way === "record" && canShareCall && (
                <div className="field">
                  <label className="tick">
                    <input type="checkbox" checked={withCall} onChange={(e) => setWithCall(e.target.checked)} />
                    <span>화상회의 소리도 녹음</span>
                  </label>
                  {withCall && <p className="small dim">시작할 때 회의 창을 고르고 ‘오디오 공유’를 켜세요</p>}
                </div>
              )}
              <div className="field">
                <label htmlFor="context">참고할 내용</label>
                <textarea
                  id="context"
                  className="input"
                  rows={4}
                  maxLength={ROOM}
                  placeholder="참석자, 안건, 지난번 이야기"
                  value={context}
                  onChange={(e) => setContext(e.target.value)}
                />
                <div className="row">
                  <PaperText busy={reading} onBusy={setReading} onText={put} full={context.length >= ROOM - 1} />
                  {past.length > 0 && (
                    <select
                      className="btn"
                      aria-label="지난 기록에서 가져오기"
                      value=""
                      onChange={(e) => {
                        const r = past.find((p) => p.id === e.target.value);
                        if (r) setContext((old) => add(old, `지난번(${day(r.recorded_at)}) ${r.brief}`));
                      }}
                    >
                      <option value="">지난 기록에서 가져오기</option>
                      {past.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.title}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              </div>
            </div>
          </details>
          {into && into.members > 0 && (
            <p className="state look">
              ‘{into.name}’ 폴더를 함께 쓰는 {into.members}명도 봅니다
            </p>
          )}
          {progress !== null ? (
            <div className="field" role="status">
              <div className="meter">
                <i style={{ transform: `scaleX(${progress})` }} />
              </div>
              <p className="num small dim">올리는 중 {Math.round(progress * 100)}%</p>
            </div>
          ) : (
            <button type="button" className="btn main-action" disabled={busy || !form || (way === "file" && !file)} onClick={start}>
              {way === "record" ? "녹음 시작" : "올리고 받아쓰기"}
            </button>
          )}
        </div>
      </div>
    </main>
  );
}

/** Puts the text of a file where the person can see and shorten it. The file itself is not kept. */
type PaperProps = { busy: boolean; onBusy: (busy: boolean) => void; onText: (text: string) => boolean; full: boolean };

function PaperText({ busy, onBusy, onText, full }: PaperProps) {
  const [state, setState] = useState("");
  const read = async (file: File) => {
    if (file.size > PAPER_SIZE) return setState("파일이 너무 큽니다. 20MB까지 읽을 수 있습니다.");
    onBusy(true);
    setState(`‘${file.name}’ 읽는 중`);
    try {
      const { text, whole } = await api.post<{ text: string; whole: boolean }>("/paper-text", file);
      const cut = onText(text);
      setState(
        [
          cut && `앞부분만 넣었습니다. ${ROOM.toLocaleString()}자까지 들어갑니다.`,
          !whole && "읽지 못한 쪽이 있습니다. 빠진 내용을 확인해 주세요.",
        ]
          .filter(Boolean)
          .join(" "),
      );
    } catch (e) {
      setState(e instanceof ApiError ? e.message : "파일을 읽지 못했습니다. 다시 골라 주세요.");
    }
    onBusy(false);
  };
  return (
    <>
      <label className="btn">
        파일에서 가져오기
        <input
          type="file"
          className="sr"
          accept={PAPERS}
          disabled={busy || full}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = ""; // so that the same file can be picked again
            if (file) void read(file);
          }}
        />
      </label>
      <p className="told-back small dim" role="status">
        {state}
      </p>
    </>
  );
}

function Drop({ file, onFile }: { file: File | null; onFile: (f: File | null) => void }) {
  const [over, setOver] = useState(false);
  return (
    <label
      className={over ? "drop over" : "drop"}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        onFile(e.dataTransfer.files[0] ?? null);
      }}
    >
      <span>{file ? file.name : "녹음 파일 고르기"}</span>
      {file && <span className="num small dim">{size(file.size)}</span>}
      <input type="file" className="sr" accept={SOUND} onChange={(e) => onFile(e.target.files?.[0] ?? null)} />
    </label>
  );
}

function useMicTest(device: string) {
  const [on, setOn] = useState(false);
  const [noisy, setNoisy] = useState(false);
  const source = useRef<Source | null>(null);
  const meter = useRef<HTMLElement>(null);
  const wanted = useRef<object | null>(null); // the microphone being opened, which takes a while
  const stop = async () => {
    wanted.current = null;
    const s = source.current;
    source.current = null;
    setOn(false);
    await s?.stop();
  };
  const start = async () => {
    if (wanted.current) return;
    const me = {};
    wanted.current = me;
    try {
      const s = await listen(device, false);
      if (wanted.current !== me) return void s.stop();
      source.current = s;
      let level = 0;
      const room = new Room();
      setNoisy(false);
      s.onSound = (samples, peak) => {
        setNoisy(room.hear(samples));
        level = Math.max(peak, level * 0.6);
        if (meter.current) meter.current.style.transform = `scaleX(${Math.min(1, level * 1.4)})`;
      };
      setOn(true);
    } catch (e) {
      fail(e);
    } finally {
      if (wanted.current === me) wanted.current = null;
    }
  };
  // Another microphone ends the test of the last one
  useEffect(() => () => void stop(), [device]);
  return { on, noisy, start, stop, meter };
}
