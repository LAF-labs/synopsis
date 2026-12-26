import { useEffect, useRef, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { Choice } from "../parts/Bar";
import { Dialog } from "../parts/Dialog";
import { useShelf } from "../parts/Shell";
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
    onClose();
  };
  return (
    <Dialog title="내보내기" submit="파일로 저장" busy={!note && !transcript} onSubmit={save} onClose={onClose}>
      <Choice
        name="파일 형식"
        value={format}
        options={[
          ["docx", "Word"],
          ["txt", "텍스트"],
          ["md", "Markdown"],
          ["json", "JSON"],
        ]}
        onChange={setFormat}
      />
      <div className="field">
        <Tick on={note} set={setNote} name={paper ?? "정리"} />
        {words && <Tick on={transcript} set={setTranscript} name="원문" />}
        <Tick on={masked} set={setMasked} name="주민등록번호, 전화번호, 카드·계좌번호 가리기" />
      </div>
      {note && left > 0 && <p className="state look">확인하지 않은 줄 {left}개</p>}
    </Dialog>
  );
}

export function Tick({ on, set, name }: { on: boolean; set: (on: boolean) => void; name: string }) {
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
      say(to === "none" ? `${called(p)}님과 공유를 끝냈습니다` : `${called(p)}님과 공유했습니다`);
    }, fail);
  // Two people of one name are told apart by what they sign in with.
  const called = (p: Person) => (people?.some((o) => o.id !== p.id && o.name === p.name) ? `${p.name} (${p.login})` : p.name);
  return (
    <>
      {people?.length === 0 && <p>다른 사용자가 없습니다</p>}
      <ul>
        {people?.map((p) => (
          <li key={p.id} className="person">
            <span>{called(p)}</span>
            <select
              className="btn"
              aria-label={`${called(p)} 권한`}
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
      <div className="field">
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
        <input id="new-folder" className="input" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
    </Dialog>
  );
}

/** Other papers from the same talk. Those for the other side are made only from lines that a person has checked. */
export function PaperDialog({ record, act, onMade, onClose }: Props & { onMade: (sheet: number) => void }) {
  const { forms } = useShelf();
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
      <div className="paper-list" role="radiogroup" aria-label="만들 문서">
        {all.map((f) => (
          <label key={f.id} className="tick">
            <input type="radio" name="paper" checked={chosen === f.id} onChange={() => setChosen(f.id)} />
            <span>{f.name}</span>
          </label>
        ))}
      </div>
      {letter && !checked && <p className="state look">상대에게 줄 글은 확인한 줄로만 씁니다. 먼저 정리에서 줄을 확인해 주세요</p>}
    </Dialog>
  );
}

export function RewriteDialog({ record, act, onClose }: Props) {
  const { forms } = useShelf();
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
          ? "직접 고친 줄까지 모두 사라지고 새로 만듭니다."
          : "직접 쓰거나 고친 줄은 그대로 두고 나머지를 새로 만듭니다."}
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
      <HowMany value={speakers} set={setSpeakers} />
      <p>원문과 정리에 직접 고친 내용이 모두 사라집니다.</p>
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
      <p>녹음을 끝내면 전체를 다시 정리합니다. 고친 줄은 남고 확인 표시는 지워집니다.</p>
      <Told told={told} onTold={setTold} missed={missed} box={box} />
      <HowMany value={speakers} set={setSpeakers} />
    </Dialog>
  );
}

function HowMany({ value, set }: { value: number; set: (n: number) => void }) {
  return (
    <label className="field">
      <span>말하는 사람 수</span>
      <select className="input" value={value} onChange={(e) => set(Number(e.target.value))}>
        {[0, 1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
          <option key={n} value={n}>
            {n ? `${n}명` : "모름"}
          </option>
        ))}
      </select>
    </label>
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
        <p className="small dim" role="status">
          {old.trim() && `${count}곳`}
        </p>
      </div>
      <div className="field">
        <label htmlFor="new">바른 말</label>
        <input id="new" className="input" maxLength={60} value={now} onChange={(e) => setNow(e.target.value)} />
      </div>
      {old.trim().length > 1 && <Tick on={remember} set={setRemember} name="다음 기록부터 저절로 고치기" />}
    </Dialog>
  );
}
