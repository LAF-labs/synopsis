import { useEffect, useRef, useState } from "react";
import { useHere } from "../App";
import { api, upload } from "../api";
import { day, size } from "../format";
import { Icon } from "../parts/Icon";
import { fail } from "../parts/toast";
import { hand } from "../recorder/handoff";
import { type Source, listen, microphones } from "../recorder/microphone";
import { go } from "../router";
import type { Entry, Folder } from "../types";
import { useForms } from "./Home";

const SOUND = ".mp3,.m4a,.wav,.flac,.ogg,.opus,.webm,.mp4,.mov,.aac,.wma,.amr,.3gp,audio/*,video/*";

export function PreparePage({ templateId }: { templateId: string }) {
  const { settings } = useHere();
  const forms = useForms();
  const [formId, setFormId] = useState(templateId);
  const form = forms.find((f) => f.id === formId);
  const [title, setTitle] = useState("");
  const [context, setContext] = useState("");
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
  const consent = useRef<HTMLInputElement>(null);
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

  const create = async (recordedAt?: number) => {
    const body = {
      template_id: formId,
      title,
      context,
      speakers,
      other_language: language,
      folder_id: into?.id ?? "",
      recorded_at: recordedAt,
      consent: { told, how: told ? "시작하기 전에 말로 알리고 동의를 받음" : "" },
    };
    return (await api.post<{ id: string }>("/records", body)).id;
  };
  const start = async () => {
    if (settings.consent_required && !told) {
      setAsked(true);
      consent.current?.focus();
      return;
    }
    setBusy(true);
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
    <main className="wrap slim">
      <div className="head">
        <div>
          <h1>{form ? `${form.name} 기록하기` : " "}</h1>
          {into && (
            <p className="quiet">
              ‘{into.name}’ 폴더에 넣습니다.{into.members > 0 && " 함께 쓰는 폴더라서 폴더를 쓰는 사람도 이 기록을 봅니다."}
            </p>
          )}
        </div>
      </div>
      <div className="sheet stack">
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
                <p className="hint">말할 때 막대가 절반쯤 차면 알맞습니다. 거의 움직이지 않으면 마이크를 가까이 두세요.</p>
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

        <div className="field">
          <span className="label">녹음을 알리셨나요?</span>
          <p className="script">
            기록을 정확하게 남기려고 대화를 녹음하겠습니다. 녹음은 이 기관 안의 서버에만 저장되고 밖으로 나가지 않습니다. 괜찮으시겠어요?
          </p>
          <label className="tick">
            <input
              ref={consent}
              type="checkbox"
              checked={told}
              aria-invalid={asked && !told}
              aria-describedby="consent-problem"
              onChange={(e) => setTold(e.target.checked)}
            />
            <span>참석한 사람 모두에게 알리고 동의를 받았습니다</span>
          </label>
          <p id="consent-problem" className="problem" role="alert" hidden={!asked || told}>
            녹음한다고 알린 뒤 위 칸을 눌러 주세요.
          </p>
        </div>

        <details>
          <summary className="label" style={{ cursor: "pointer", minHeight: "3.2rem" }}>
            제목, 폴더, 외국어, 미리 알려 줄 것 (선택)
          </summary>
          <div className="stack" style={{ marginTop: "1.6rem" }}>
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
              <textarea id="context" className="input" maxLength={3000} value={context} onChange={(e) => setContext(e.target.value)} />
              <p className="hint">참석자, 안건, 지난번 내용처럼 정리할 때 참고할 것. 기록에 그대로 옮기지는 않습니다.</p>
              {past.length > 0 && (
                <select
                  className="input"
                  aria-label="지난 기록에서 가져오기"
                  value=""
                  onChange={(e) => {
                    const r = past.find((p) => p.id === e.target.value);
                    if (r) setContext((old) => `${old}${old && "\n"}지난번(${day(r.recorded_at)}) ${r.title}: ${r.gist}`.slice(0, 3000));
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
            <div className="field">
              <label htmlFor="form">양식</label>
              <select id="form" className="input" value={formId} onChange={(e) => setFormId(e.target.value)}>
                {forms.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
              <p className="hint">칸: {form?.sections.map((s) => s.title).join(", ")}</p>
            </div>
          </div>
        </details>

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
    </main>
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
      s.onSound = (_, peak) => {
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
  return { on, start, stop, meter };
}
