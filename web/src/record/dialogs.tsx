import { useEffect, useRef, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { useForms } from "../pages/Home";
import { Dialog } from "../parts/Dialog";
import { Told, consent } from "../parts/Told";
import { fail, say } from "../parts/toast";
import { hand, take } from "../recorder/handoff";
import { type Source, listen } from "../recorder/microphone";
import type { Folder, Form, RecordData } from "../types";

type Act = (work: Promise<unknown>, done?: string) => Promise<boolean>;
interface Props {
  record: RecordData;
  act: Act;
  onClose: () => void;
}

export function ExportDialog({ record, sheet, onClose }: Omit<Props, "act"> & { sheet: number }) {
  const paper = record.sheets.find((s) => s.id === sheet)?.form.name;
  const words = record.access !== "note";
  const items = record.items.filter((i) => i.sheet === sheet);
  const [format, setFormat] = useState("docx");
  const [note, setNote] = useState(items.length > 0);
  const [transcript, setTranscript] = useState(words && !sheet);
  const [masked, setMasked] = useState(true);
  const left = items.filter((i) => !i.checked_at).length;
  const save = () => {
    const a = document.createElement("a");
    a.href = `/api/records/${record.id}/export?${new URLSearchParams({ format, note: `${note}`, transcript: `${transcript}`, masked: `${masked}`, sheet: `${sheet}` })}`;
    a.download = "";
    a.click();
    say("파일로 저장합니다");
    onClose();
  };
  return (
    <Dialog title="내보내기" submit="파일로 저장" busy={!note && !transcript} onSubmit={save} onClose={onClose}>
      <fieldset className="field">
        <legend>파일 형식</legend>
        <div className="choices">
          {[
            ["docx", "Word"],
            ["txt", "텍스트"],
            ["md", "Markdown"],
            ["json", "JSON"],
          ].map(([value, name]) => (
            <label key={value} className="choice">
              <input type="radio" name="format" checked={format === value} onChange={() => setFormat(value as string)} />
              <span>{name}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset className="field">
        <legend>넣을 것</legend>
        <Tick on={note} set={setNote} name={paper ?? "정리"} />
        {words && <Tick on={transcript} set={setTranscript} name="원문 (줄 번호를 붙입니다)" />}
      </fieldset>
      <Tick on={masked} set={setMasked} name="주민등록번호, 전화번호, 카드·계좌번호 가리기" />
      {note && left > 0 && (
        <p className="notice">
          아직 확인하지 않은 줄이 {left}개 있습니다. 파일 앞머리에도 {items.length}줄 중 {items.length - left}줄 확인이라고 적힙니다.
        </p>
      )}
      <p className="quiet small">저장한 파일은 Synopsis의 보호를 받지 않습니다. 내보낸 사실은 접근 기록에 남습니다.</p>
    </Dialog>
  );
}

function Tick({ on, set, name }: { on: boolean; set: (on: boolean) => void; name: string }) {
  return (
    <label className="tick">
      <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} />
      <span>{name}</span>
    </label>
  );
}

export interface Person {
  id: string;
  name: string;
  login: string;
}

export function ShareDialog({ record, onClose }: Omit<Props, "act">) {
  return (
    <Dialog title="공유" onClose={onClose}>
      <p className="quiet">고른 사람만 이 기록을 볼 수 있습니다. 관리자도 공유받지 않으면 볼 수 없습니다.</p>
      <People path={`/records/${record.id}/shares`} />
    </Dialog>
  );
}

/** Who may see something, and how much of it. */
export function People({ path }: { path: string }) {
  const [people, setPeople] = useState<Person[] | null>(null);
  const [access, setAccess] = useState<Record<string, string>>({});
  useEffect(() => {
    Promise.all([api.get<Person[]>("/people"), api.get<(Person & { access: string })[]>(path)]).then(
      ([all, now]) => {
        setAccess(Object.fromEntries(now.map((s) => [s.id, s.access])));
        setPeople(all);
      },
      fail,
    );
  }, [path]);
  const change = (p: Person, to: string) =>
    api.put(path, { user_id: p.id, access: to }).then(() => {
      setAccess((old) => ({ ...old, [p.id]: to }));
      say(to === "none" ? `${p.name}님과 공유를 끝냈습니다` : `${p.name}님과 공유했습니다`);
    }, fail);
  return (
    <>
      {people?.length === 0 && <p>함께 쓰는 사람이 아직 없습니다. 관리자가 사람을 추가하면 여기에 나옵니다.</p>}
      <ul className="plain-list">
        {people?.map((p) => (
          <li key={p.id} className="row" style={{ justifyContent: "space-between", paddingBlock: "0.8rem" }}>
            <span>
              {p.name} <span className="quiet small">{p.login}</span>
            </span>
            <select
              className="input"
              style={{ width: "16rem" }}
              aria-label={`${p.name} 권한`}
              value={access[p.id] ?? "none"}
              onChange={(e) => change(p, e.target.value)}
            >
              <option value="none">공유 안 함</option>
              <option value="note">정리만 보기</option>
              <option value="view">원문까지 보기</option>
              <option value="edit">고치기까지</option>
            </select>
          </li>
        ))}
      </ul>
    </>
  );
}

export function FolderDialog({ record, act, onClose }: Props) {
  const [folders, setFolders] = useState<Folder[]>([]);
  const [name, setName] = useState("");
  useEffect(() => {
    api.get<Folder[]>("/folders").then((all) => setFolders(all.filter((f) => f.access === "own" || f.access === "edit")), fail);
  }, []);
  const inside = new Set(record.folders.map((f) => f.id));
  const file = (id: string, to: boolean) => act(api.put(`/folders/${id}/records`, { record_id: record.id, inside: to }));
  const make = async () => {
    const work = async () => {
      const { id } = await api.post<{ id: string }>("/folders", { name });
      await api.put(`/folders/${id}/records`, { record_id: record.id, inside: true });
    };
    if (await act(work(), "새 폴더에 넣었습니다")) onClose();
  };
  return (
    <Dialog title="폴더에 넣기" submit="새 폴더에 넣기" cancel="닫기" busy={!name.trim()} onSubmit={make} onClose={onClose}>
      <p className="quiet">한 기록을 여러 폴더에 넣을 수 있습니다. 함께 쓰는 폴더에 넣으면 그 폴더를 쓰는 사람도 이 기록을 봅니다.</p>
      <div>
        {folders.map((f) => (
          <Tick
            key={f.id}
            on={inside.has(f.id)}
            set={(on) => file(f.id, on)}
            name={f.members || f.access !== "own" ? `${f.name} (함께 씀)` : f.name}
          />
        ))}
      </div>
      <div className="field">
        <label htmlFor="new-folder">새 폴더</label>
        <input id="new-folder" className="input" maxLength={60} placeholder="예: 김OO 사건, 3분기 기획" value={name} onChange={(e) => setName(e.target.value)} />
      </div>
    </Dialog>
  );
}

/** Other papers from the same talk. Those for the other side are made only from lines that a person has checked. */
export function PaperDialog({ record, act, onMade, onClose }: Props & { onMade: (sheet: number) => void }) {
  const forms = useForms();
  const [more, setMore] = useState<Form[]>([]);
  const [chosen, setChosen] = useState("");
  useEffect(() => {
    api.get<Form[]>("/follow-ups").then(setMore, fail);
  }, []);
  const all = [...more, ...forms.filter((f) => f.id !== record.form.id)];
  const checked = record.items.filter((i) => !i.sheet && i.checked_at).length;
  const letter = all.find((f) => f.id === chosen)?.tone === "letter";
  const make = async () => {
    const work = api.post<{ id: number }>(`/records/${record.id}/sheets`, { template_id: chosen });
    if (await act(work)) {
      onMade((await work).id);
      onClose();
    }
  };
  return (
    <Dialog title="문서 만들기" submit="만들기" busy={!chosen || (letter && !checked)} onSubmit={make} onClose={onClose}>
      <fieldset className="field">
        <legend className="sr">만들 문서</legend>
        <div className="paper-list">
          {all.map((f) => (
            <label key={f.id}>
              <input type="radio" name="paper" checked={chosen === f.id} onChange={() => setChosen(f.id)} />
              <span>
                <strong>{f.name}</strong>
                <small>{f.about}</small>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {letter && (
        <p className={checked ? "quiet" : "notice"}>
          {checked
            ? `상대가 읽을 글이라, 정리에서 확인한 ${checked}줄로만 씁니다.`
            : "상대가 읽을 글은 사람이 확인한 줄로만 씁니다. 먼저 정리에서 원문과 맞는 줄을 확인해 주세요."}
        </p>
      )}
    </Dialog>
  );
}

export function RewriteDialog({ record, act, onClose }: Props) {
  const forms = useForms();
  const [form, setForm] = useState(record.form.id);
  const other = form !== record.form.id;
  const send = async () => {
    if (await act(api.post(`/records/${record.id}/write`, other ? { template_id: form } : {}))) onClose();
  };
  return (
    <Dialog title="다시 정리" submit="다시 정리" onSubmit={send} onClose={onClose}>
      <div className="field">
        <label htmlFor="rewrite-form">양식</label>
        <select id="rewrite-form" className="input" value={form} onChange={(e) => setForm(e.target.value)}>
          {!forms.some((f) => f.id === record.form.id) && <option value={record.form.id}>{record.form.name}</option>}
          {forms.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
      </div>
      <p>
        {other
          ? "양식을 바꾸면 지금 정리는 직접 고친 줄까지 모두 사라지고, 원문을 보고 새로 만듭니다."
          : "원문을 다시 읽고 정리합니다. 직접 쓰거나 고친 줄은 그대로 두고, 나머지 줄은 새로 만듭니다."}
      </p>
    </Dialog>
  );
}

export function AgainDialog({ record, act, onClose }: Props) {
  const [speakers, setSpeakers] = useState(record.speakers_hint);
  const send = async () => {
    if (await act(api.post(`/records/${record.id}/transcribe`, { speakers }))) onClose();
  };
  return (
    <Dialog title="다시 받아쓰기" submit="다시 받아쓰기" danger onSubmit={send} onClose={onClose}>
      <HowMany name="again" value={speakers} set={setSpeakers} legend="말하는 사람 수" />
      <p>음성을 처음부터 다시 듣습니다. 원문과 정리에 직접 고친 내용은 모두 사라집니다.</p>
    </Dialog>
  );
}

export function ContinueDialog({ record, act, onClose }: Props) {
  const { settings } = useHere();
  const [speakers, setSpeakers] = useState(record.speakers_hint);
  const [told, setTold] = useState(false);
  const [missed, setMissed] = useState(false);
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLInputElement>(null);
  const closed = useRef(false);
  const close = () => {
    closed.current = true;
    onClose();
  };
  const start = async () => {
    if (settings.consent_required && !told) {
      setMissed(true);
      box.current?.focus();
      return;
    }
    setBusy(true);
    let source: Source | undefined;
    try {
      source = await listen("", false); // ask for the microphone before the record is opened again
      if (closed.current) return void source.stop();
      const work = api.post(`/records/${record.id}/continue`, { consent: consent(told), speakers });
      await work;
      if (closed.current) {
        // Cancelled while the server was opening the record: close it again as it was
        void source.stop();
        await act(api.post(`/records/${record.id}/finish`, {}));
        return;
      }
      hand(record.id, source);
      if (await act(work)) {
        // The recording page takes the microphone. If it could not be loaded, it must not stay on.
        setTimeout(() => {
          const left = take(record.id);
          if (!left) return;
          void left.stop();
          say("녹음 화면을 열지 못했습니다. 이 기록을 다시 열고 ‘이어서 녹음’을 눌러 주세요.");
          onClose();
        }, 1000);
        return;
      }
    } catch (e) {
      fail(e);
    }
    void source?.stop();
    setBusy(false);
  };
  return (
    <Dialog title="이어서 녹음하기" submit="녹음 시작" busy={busy} onSubmit={start} onClose={close}>
      <p>지금 녹음 뒤에 이어 붙입니다. 원문에서 고친 내용과 화자 이름은 그대로 두고, 녹음을 끝내면 전체를 다시 정리합니다. 직접 쓰거나 고친 줄은 남지만, 확인 표시는 새로 해야 합니다.</p>
      <Told told={told} onTold={setTold} missed={missed} box={box} />
      <HowMany name="continue" value={speakers} set={setSpeakers} legend="말하는 사람 수 (앞부분까지 모두)" />
    </Dialog>
  );
}

function HowMany({ name, value, set, legend }: { name: string; value: number; set: (n: number) => void; legend: string }) {
  return (
    <fieldset className="field">
      <legend>{legend}</legend>
      <div className="choices">
        {[0, 1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
          <label key={n} className="choice">
            <input type="radio" name={name} checked={value === n} onChange={() => set(n)} />
            <span>{n || "모름"}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function ReplaceDialog({ record, act, onClose }: Props) {
  const [old, setOld] = useState("");
  const [now, setNow] = useState("");
  const [remember, setRemember] = useState(true);
  const count = old.trim() ? record.utterances.reduce((n, u) => n + u.text.split(old.trim()).length - 1, 0) : 0;
  const send = async () => {
    const work = api.post<{ count: number }>(`/records/${record.id}/replace`, { old, new: now, remember: remember && old.trim().length > 1 });
    if (await act(work, `원문에서 ${count}곳을 바꿨습니다`)) onClose();
  };
  return (
    <Dialog title="낱말 한꺼번에 바꾸기" submit="바꾸기" busy={!count || !now.trim()} onSubmit={send} onClose={onClose}>
      <div className="field">
        <label htmlFor="old">잘못 받아쓴 말</label>
        <input id="old" className="input" autoFocus maxLength={60} value={old} onChange={(e) => setOld(e.target.value)} />
        <p className="hint" role="status">
          {old.trim() ? `원문에 ${count}곳 있습니다` : "원문에 적힌 그대로 적어 주세요"}
        </p>
      </div>
      <div className="field">
        <label htmlFor="new">바른 말</label>
        <input id="new" className="input" maxLength={60} value={now} onChange={(e) => setNow(e.target.value)} />
      </div>
      {old.trim().length > 1 && <Tick on={remember} set={setRemember} name="낱말에 넣어 다음 기록부터 저절로 고치기" />}
    </Dialog>
  );
}
