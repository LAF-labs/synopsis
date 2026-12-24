import { useEffect, useState } from "react";
import { api } from "../api";
import { moment } from "../format";
import { Dialog } from "../parts/Dialog";
import { fail, say } from "../parts/toast";
import type { RecordData } from "../types";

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

  return (
    <Dialog
      title="다른 프로그램으로 옮기기"
      submit={to ? "보내기" : "복사하기"}
      busy={busy || !ways || (!to && !text.trim())}
      onSubmit={to ? send : copy}
      onClose={onClose}
    >
      {!!ways?.programs.length && (
        <fieldset className="field">
          <legend>어떻게 옮길까요?</legend>
          <div className="choices">
            {[{ id: 0, name: "복사해서 붙여넣기" }, ...ways.programs].map((p) => (
              <label key={p.id} className="choice">
                <input type="radio" name="to" checked={to === p.id} onChange={() => setTo(p.id)} />
                <span>{p.name}</span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {items.length > 0 && left === items.length && <p className="quiet">사람이 확인한 줄이 아직 없습니다. 그 사실도 함께 옮겨집니다.</p>}
      {left > 0 && left < items.length && (
        <label className="tick">
          <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
          <span>
            사람이 확인한 {items.length - left}줄만 (전체 {items.length}줄)
          </span>
        </label>
      )}
      <label className="tick">
        <input type="checkbox" checked={masked} onChange={(e) => setMasked(e.target.checked)} />
        <span>주민등록번호, 전화번호, 카드·계좌번호 가리기</span>
      </label>
      {to ? (
        <>
          {record.access !== "note" && (
            <label className="tick">
              <input type="checkbox" checked={transcript} onChange={(e) => setTranscript(e.target.checked)} />
              <span>원문도 함께</span>
            </label>
          )}
          <div className="field">
            <label htmlFor="reference">그 프로그램에서 쓰는 번호</label>
            <input
              id="reference"
              className="input"
              maxLength={100}
              autoComplete="off"
              aria-describedby="reference-hint"
              value={reference}
              onChange={(e) => setReference(e.target.value)}
            />
            <p className="hint" id="reference-hint">
              차트 번호, 사건 번호, 고객 번호처럼 어디에 붙일 기록인지 알려 주는 번호입니다. 없으면 비워 두세요.
            </p>
          </div>
        </>
      ) : (
        <>
          <div className="field">
            <label htmlFor="layout">글의 모양</label>
            <select id="layout" className="input" value={layout} onChange={(e) => setLayout(e.target.value)}>
              {ways?.layouts.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="text">옮길 글</label>
            <textarea id="text" className="input" rows={9} value={text} aria-describedby="text-hint" onChange={(e) => setText(e.target.value)} />
            <p className="hint" id="text-hint">
              여기서 고친 것은 옮길 글에만 들어가고, 기록은 그대로입니다.
            </p>
          </div>
        </>
      )}
      {sent.length > 0 && (
        <div className="field">
          <span className="label">지금까지 보낸 것</span>
          <ul>
            {sent.map((s) => (
              <li key={s.id}>
                {s.program}
                {s.reference && ` (${s.reference})`}, {s.taken_at ? `${moment(s.taken_at)}에 가져감` : `${moment(s.sent_at)}에 보냄, 아직 가져가지 않음`}{" "}
                {!s.taken_at && (!!s.mine || record.access === "own") && (
                  <button type="button" className="btn bare small" onClick={() => takeBack(s.id)}>
                    보내기 취소
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="quiet small">옮긴 내용은 Synopsis의 보호를 받지 않습니다. 옮긴 사실은 접근 기록에 남습니다.</p>
    </Dialog>
  );
}
