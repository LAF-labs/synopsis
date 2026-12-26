import { useEffect, useState } from "react";
import { api } from "../api";
import { moment } from "../format";
import { Choice } from "../parts/Bar";
import { Dialog } from "../parts/Dialog";
import { fail, say } from "../parts/toast";
import type { RecordData } from "../types";
import { Tick } from "./dialogs";

export interface Layout {
  id: string;
  name: string;
  body: string;
  own: boolean; // written here, not one that came with Synopsis
}
export interface Ways {
  layouts: Layout[];
  programs: { id: number; name: string }[];
  names: string[];
}
interface Sending {
  id: number;
  program: string;
  reference: string;
  sent_at: number;
  taken_at: number | null;
  mine: number;
}

const LAST = "synopsis.layout";

/** Into any other program: by the clipboard, or left for a program that comes and takes it. */
export function MoveDialog({ record, sheet, onClose }: { record: RecordData; sheet: number; onClose: () => void }) {
  const items = record.items.filter((i) => i.sheet === sheet);
  const left = items.filter((i) => !i.checked_at).length;
  const [ways, setWays] = useState<Ways | null>(null);
  const [to, setTo] = useState(0); // 0: the clipboard
  const [checked, setChecked] = useState(left < items.length);
  const [masked, setMasked] = useState(true);
  const [layout, setLayout] = useState(() => localStorage.getItem(LAST) ?? "full");
  const [text, setText] = useState("");
  const [reference, setReference] = useState("");
  const [transcript, setTranscript] = useState(false);
  const [sent, setSent] = useState<Sending[]>([]);
  const [busy, setBusy] = useState(false);
  const base = `/records/${record.id}`;

  useEffect(() => {
    api.get<Ways>("/move").then((found) => {
      setWays(found);
      setLayout((now) => (found.layouts.some((x) => x.id === now) ? now : "full"));
    }, fail);
    api.get<Sending[]>(`/records/${record.id}/sent`).then(setSent, fail);
  }, [record.id]);
  useEffect(() => {
    if (!ways || to) return;
    let old = false;
    setText(""); // never copy what was laid out for other choices
    const asked = new URLSearchParams({ layout, masked: `${masked}`, checked: `${checked}`, sheet: `${sheet}` });
    api.get<{ text: string }>(`/records/${record.id}/paste?${asked}`).then((r) => old || setText(r.text), fail);
    return () => {
      old = true;
    };
  }, [ways, to, layout, masked, checked, sheet, record.id]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      return say("복사하지 못했습니다. 글을 직접 골라 복사해 주세요");
    }
    localStorage.setItem(LAST, layout);
    api.post(`${base}/copied`).catch(fail);
    say("복사했습니다. 옮길 프로그램의 칸에 붙여넣으세요");
    onClose();
  };
  const send = async () => {
    setBusy(true);
    try {
      await api.post(`${base}/send`, { program: to, reference, transcript, masked, checked, sheet });
      say("보냈습니다. 그 프로그램이 곧 가져갑니다");
      onClose();
    } catch (e) {
      fail(e as Error);
      setBusy(false);
    }
  };
  const takeBack = (id: number) =>
    api.delete(`${base}/sent/${id}`).then(() => {
      setSent((all) => all.filter((x) => x.id !== id));
      say("보내기를 취소했습니다");
    }, fail);

  const program = ways?.programs.find((p) => p.id === to)?.name;

  return (
    <Dialog
      title="다른 프로그램으로 옮기기"
      submit={to ? "보내기" : "복사하기"}
      busy={busy || !ways || (!to && !text.trim())}
      onSubmit={to ? send : copy}
      onClose={onClose}
    >
      {!!ways?.programs.length && (
        <Choice name="옮기는 방법" value={to} options={[[0, "붙여넣기"], ...ways.programs.map((p) => [p.id, p.name] as const)]} onChange={setTo} />
      )}
      <div className="field">
        {left > 0 && left < items.length && <Tick on={checked} set={setChecked} name={`사람이 확인한 ${items.length - left}줄만`} />}
        <Tick on={masked} set={setMasked} name="주민등록번호, 전화번호, 카드·계좌번호 가리기" />
        {!!to && record.access !== "note" && <Tick on={transcript} set={setTranscript} name="원문도 함께" />}
      </div>
      {to ? (
        <label className="field">
          <span>받는 쪽 번호</span>
          <input
            className="input"
            maxLength={100}
            autoComplete="off"
            placeholder="차트 번호, 사건 번호"
            value={reference}
            onChange={(e) => setReference(e.target.value)}
          />
        </label>
      ) : (
        <>
          <label className="field">
            <span>글의 모양</span>
            <select className="input" value={layout} onChange={(e) => setLayout(e.target.value)}>
              {ways?.layouts.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
          </label>
          <textarea className="input" aria-label="옮길 글" rows={9} value={text} onChange={(e) => setText(e.target.value)} />
        </>
      )}
      {!checked && left > 0 && <p className="state look">확인하지 않은 줄 {left}개</p>}
      {program && <p className="state look">{program}에서 볼 수 있는 사람이 모두 보게 됩니다</p>}
      {sent.map((s) => (
        <div key={s.id} className="person">
          <span>{[s.program, s.reference, s.taken_at ? `${moment(s.taken_at)} 가져감` : `${moment(s.sent_at)} 보냄`].filter(Boolean).join(", ")}</span>
          {!s.taken_at && (!!s.mine || record.access === "own") && (
            <button type="button" className="btn" onClick={() => takeBack(s.id)}>
              보내기 취소
            </button>
          )}
        </div>
      ))}
    </Dialog>
  );
}
