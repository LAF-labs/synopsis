import { useEffect, useRef, useState } from "react";
import { useHere } from "../App";
import { ApiError, api, upload } from "../api";
import { day, size } from "../format";
import { Icon } from "../parts/Icon";
import { useShelf } from "../parts/Shell";
import { Told, consent } from "../parts/Told";
import { useWide } from "../parts/useWide";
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
  const wide = useWide(1001);
  const [formId, setFormId] = useState(templateId);
  const form = forms.find((f) => f.id === formId);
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
    api.get<Entry[]>(`/records${folder ? `?folder=${folder}` : ""}`).then((all) => setPast(all.filter((r) => r.gist).slice(0, 30)), fail);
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
      template_id: formId,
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
  const start = async () => {
    if (settings.consent_required && !told) {
      setAsked(true);
      box.current?.focus();
      return;
    }
    setBusy(true);
    if (reading) say("다 읽지 못한 파일은 넣지 않고 시작합니다."); // the talk does not wait for a paper
    try {
      if (way === "file" && file) {
        setProgress(0);
        const id = await create(file.lastModified / 1000);
        await upload(`/records/${id}/upload`, file, setProgress);
        go(`/record/${id}`);
      } else {
        await mic.stop();
        const source = await listen(device, withCall); // ask for the microphone before making a record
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

  if (forms.length && !form) {
    go("/", true);
    return null;
  }
  const into = folders.find((f) => f.id === folder);
  const canShareCall = "getDisplayMedia" in (navigator.mediaDevices ?? {});
  return (
    <main className="wrap prepare">
      <div className="head">
        <div>
          <h1>새 기록</h1>
          {form && <p className="quiet">{form.sections.map((s) => s.title).join(", ")} 칸으로 정리합니다.</p>}
          {into && (
            <p className="quiet">
              ‘{into.name}’ 폴더에 넣습니다.{into.members > 0 && " 함께 쓰는 폴더라서 폴더를 쓰는 사람도 이 기록을 봅니다."}
            </p>
          )}
        </div>
      </div>
      <fieldset className="kinds">
        <legend className="sr">대화의 종류</legend>
        {forms.map((f) => (
          <label key={f.id}>
            <input type="radio" name="form" checked={formId === f.id} onChange={() => setFormId(f.id)} />
            <span>{f.name}</span>
          </label>
        ))}
      </fieldset>
      <div className="ready">
        <div className="stack">
        <fieldset className="field">
          <legend className="sr">기록 방법</legend>
          <div className="choices">
            {(["record", "file"] as const).map((w) => (
              <label key={w} className="choice">
                <input type="radio" name="way" checked={way === w} onChange={() => setWay(w)} />
                <span>{w === "record" ? "지금 녹음하기" : "녹음 파일 올리기"}</span>
              </label>
            ))}
          </div>
        </fieldset>

        {way === "file" ? (
          <Drop file={file} onFile={setFile} />
        ) : (
          <div className="field">
            <label htmlFor="device">마이크</label>
            <div className="row" style={{ flexWrap: "nowrap" }}>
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
              <button type="button" className="btn plain" onClick={mic.on ? mic.stop : mic.start}>
                {mic.on ? "확인 끝내기" : "소리 확인"}
              </button>
            </div>
            {mic.on && (
              <>
                <div className="meter" aria-hidden="true">
                  <i ref={mic.meter} style={{ transform: "scaleX(0)" }} />
                </div>
                <p className="hint">
                  평소처럼 몇 마디 말해 보세요. 말할 때만 막대가 절반쯤 차면 알맞습니다. 거의 움직이지 않으면 마이크를 가까이 두세요.
                </p>
                <div role="status">
                  {mic.noisy && <p className="notice">말소리가 주변 소리에 묻혀 잘못 받아쓸 수 있습니다. 마이크를 말하는 사람 가까이 두거나 조용한 곳으로 옮겨 주세요.</p>}
                </div>
              </>
            )}
            {canShareCall && (
              <label className="tick">
                <input type="checkbox" checked={withCall} onChange={(e) => setWithCall(e.target.checked)} />
                <span>
                  화상회의 상대방 소리도 함께 녹음
                  <br />
                  <span className="hint">시작할 때 회의 창을 고르고 ‘오디오 공유’를 켜 주세요. 화면은 녹화하지 않습니다.</span>
                </span>
              </label>
            )}
          </div>
        )}

        <Told told={told} onTold={setTold} missed={asked} box={box} />

        {progress !== null && (
          <div className="field">
            <div className="bar">
              <i style={{ width: `${progress * 100}%` }} />
            </div>
            <p className="num">올리는 중 {Math.round(progress * 100)}%. 끝날 때까지 이 창을 닫지 마세요.</p>
          </div>
        )}
        <div className="row">
          <button type="button" className="btn" style={{ flex: "1 1 24rem" }} disabled={busy || !form || (way === "file" && !file)} onClick={start}>
            <Icon name={way === "record" ? "mic" : "file"} />
            {way === "record" ? "녹음 시작" : "올리고 받아쓰기"}
          </button>
          <button type="button" className="btn plain" onClick={() => go("/")}>
            취소
          </button>
        </div>
        </div>
        <details open={wide || undefined}>
          <summary className="label" onClick={(e) => wide && e.preventDefault()}>
            제목, 폴더, 외국어, 미리 알려 줄 것 (선택)
          </summary>
          <div className="stack">
            <div className="field">
              <label htmlFor="title">제목</label>
              <input id="title" className="input" maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} />
              <p className="hint">비워 두면 내용을 보고 붙입니다.</p>
            </div>
            {folders.length > 0 && (
              <div className="field">
                <label htmlFor="folder">폴더</label>
                <select id="folder" className="input" value={folder} onChange={(e) => setFolder(e.target.value)}>
                  <option value="">넣지 않음</option>
                  {folders.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div className="field">
              <label htmlFor="language">외국어로 말하는 사람</label>
              <select id="language" className="input" value={language} onChange={(e) => setLanguage(e.target.value)}>
                <option value="">없음</option>
                {Object.entries(languages).map(([code, name]) => (
                  <option key={code} value={code}>
                    {name}
                  </option>
                ))}
              </select>
              {language && <p className="hint">한국어는 {languages[language]}로, {languages[language]}는 한국어로 옮겨 나란히 보여 줍니다. 기계 번역이므로 중요한 말은 되물어 확인하세요.</p>}
            </div>
            <fieldset className="field">
              <legend>말하는 사람 수</legend>
              <div className="choices">
                {[0, 1, 2, 3, 4, 5, 6].map((n) => (
                  <label key={n} className="choice">
                    <input type="radio" name="speakers" checked={speakers === n} onChange={() => setSpeakers(n)} />
                    <span>{n || "모름"}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="field">
              <label htmlFor="context">미리 알려 줄 것</label>
              <textarea id="context" className="input" maxLength={ROOM} value={context} onChange={(e) => setContext(e.target.value)} />
              <p className="hint">참석자, 안건, 지난번 내용처럼 정리할 때 참고할 것. 기록에 그대로 옮기지는 않습니다.</p>
              <PaperText busy={reading} onBusy={setReading} onText={put} full={context.length >= ROOM - 1} />
              {past.length > 0 && (
                <select
                  className="input"
                  aria-label="지난 기록에서 가져오기"
                  value=""
                  onChange={(e) => {
                    const r = past.find((p) => p.id === e.target.value);
                    if (r) setContext((old) => add(old, `지난번(${day(r.recorded_at)}) ${r.title}: ${r.gist}`));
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
        </details>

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
    setState(`‘${file.name}’을 읽고 있습니다.`);
    try {
      const { text, whole } = await api.post<{ text: string; whole: boolean }>("/paper-text", file);
      const cut = onText(text);
      setState(
        [
          cut ? `‘${file.name}’의 앞부분만 넣었습니다.` : `‘${file.name}’의 글을 넣었습니다.`,
          !whole && "읽지 못한 쪽이 있으니 빠진 내용을 확인해 주세요.",
          cut ? `모두 ${ROOM.toLocaleString()}자까지 들어가니, 필요한 대목만 남기고 줄여 주세요.` : "필요 없는 대목은 지워 주세요.",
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
    <div className="row">
      <label className="btn plain small">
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
      <p className="hint" role="status">
        {state || "PDF, 워드(docx), 한글(hwpx), 텍스트. 파일은 저장하지 않고 글만 옮깁니다."}
      </p>
    </div>
  );
}

function Drop({ file, onFile }: { file: File | null; onFile: (f: File | null) => void }) {
  const [over, setOver] = useState(false);
  return (
    <div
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
      {file ? (
        <p>
          <strong>{file.name}</strong> <span className="quiet num">{size(file.size)}</span>
        </p>
      ) : (
        <p>여기에 파일을 끌어 놓거나</p>
      )}
      <label className="btn plain">
        {file ? "다른 파일 고르기" : "파일 고르기"}
        <input type="file" className="sr" accept={SOUND} onChange={(e) => onFile(e.target.files?.[0] ?? null)} />
      </label>
      <p className="hint quiet small">mp3, m4a, wav와 동영상 파일을 받습니다</p>
    </div>
  );
}

function useMicTest(device: string) {
  const [on, setOn] = useState(false);
  const [noisy, setNoisy] = useState(false);
  const source = useRef<Source | null>(null);
  const meter = useRef<HTMLElement>(null);
  const stop = async () => {
    const s = source.current;
    source.current = null;
    setOn(false);
    await s?.stop();
  };
  const start = async () => {
    try {
      const s = await listen(device, false);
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
    }
  };
  // Another microphone ends the test of the last one
  useEffect(() => () => void stop(), [device]);
  return { on, noisy, start, stop, meter };
}
