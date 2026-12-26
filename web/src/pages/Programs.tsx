import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { moment } from "../format";
import { Dialog } from "../parts/Dialog";
import { fail, say } from "../parts/toast";
import type { Layout, Ways } from "../record/Move";

interface Program {
  id: number;
  name: string;
  created_at: number;
  seen_at: number | null;
  waiting: number;
}

/** How records get into the other programs of this place. */
export function Programs() {
  const [ways, setWays] = useState<Ways | null>(null);
  const [programs, setPrograms] = useState<Program[]>([]);
  const [open, setOpen] = useState<{ layout: Partial<Layout> } | { drop: Program } | "program" | null>(null);
  const load = useCallback(() => {
    api.get<Ways>("/move").then(setWays, fail);
    api.get<Program[]>("/admin/programs").then(setPrograms, fail);
  }, []);
  useEffect(load, [load]);
  const close = () => {
    setOpen(null);
    load();
  };
  return (
    <>
      <div className="scroll">
        <table className="table">
          <thead>
            <tr>
              <th className="grow">받아 가는 프로그램</th>
              <th className="n">기다리는 기록</th>
              <th className="wide">마지막으로 옴</th>
            </tr>
          </thead>
          <tbody>
            {programs.map((p) => (
              <tr key={p.id} onClick={() => setOpen({ drop: p })}>
                <td className="grow">
                  <button type="button">{p.name}</button>
                </td>
                <td className="n">{p.waiting}</td>
                <td className="num dim wide">{p.seen_at ? moment(p.seen_at) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button type="button" className="btn main-action below" onClick={() => setOpen("program")}>
        프로그램 추가
      </button>
      <div className="scroll">
        <table className="table">
          <thead>
            <tr>
              <th className="grow">붙여넣을 글의 모양</th>
              <th>만든 곳</th>
            </tr>
          </thead>
          <tbody>
            {ways?.layouts.map((x) => {
              const layout = x.own ? x : { name: `${x.name} 2`, body: x.body }; // ours are a start for their own
              return (
                <tr key={x.id} onClick={() => setOpen({ layout })}>
                  <td className="grow">
                    <button type="button">{x.name}</button>
                  </td>
                  <td className="dim">{x.own ? "우리 기관" : "기본"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <button type="button" className="btn below" onClick={() => setOpen({ layout: {} })}>
        모양 추가
      </button>
      {open === "program" && <ProgramDialog onClose={close} />}
      {open && open !== "program" && "layout" in open && <LayoutDialog layout={open.layout} names={ways?.names ?? []} onClose={close} />}
      {open && open !== "program" && "drop" in open && (
        <Dialog
          title={`${open.drop.name} 연결을 끊을까요?`}
          danger
          submit="연결 끊기"
          onSubmit={() => api.delete(`/admin/programs/${open.drop.id}`).then(close, fail)}
          onClose={close}
        >
          <p>열쇠를 더 쓸 수 없고, 가져가지 않은 기록 {open.drop.waiting}개는 보내지지 않습니다. 이미 가져간 기록은 그 프로그램에 남습니다.</p>
        </Dialog>
      )}
    </>
  );
}

function LayoutDialog({ layout, names, onClose }: { layout: Partial<Layout>; names: string[]; onClose: () => void }) {
  const [name, setName] = useState(layout.name ?? "");
  const [body, setBody] = useState(layout.body ?? "");
  const box = useRef<HTMLTextAreaElement>(null);
  const put = (word: string) => {
    const at = box.current?.selectionStart ?? body.length;
    setBody(`${body.slice(0, at)}{${word}}${body.slice(box.current?.selectionEnd ?? at)}`);
    box.current?.focus();
  };
  const done = (what: string) => () => {
    say(what);
    onClose();
  };
  const save = () =>
    (layout.id ? api.put(`/admin/layouts/${layout.id}`, { name, body }) : api.post("/admin/layouts", { name, body })).then(done("모양을 저장했습니다"), fail);
  return (
    <Dialog title={layout.id ? "모양 고치기" : "모양 추가"} submit="저장" busy={!name.trim() || !body.trim()} onSubmit={save} onClose={onClose}>
      <label className="field">
        <span>이름</span>
        <input className="input" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="field">
        <span>모양</span>
        <textarea
          ref={box}
          className="input"
          rows={9}
          maxLength={4000}
          placeholder={"{일시}\n\n할 일\n- {할 일}"}
          value={body}
          onChange={(e) => setBody(e.target.value)}
        />
      </label>
      <div className="row" role="group" aria-label="넣을 것">
        {names.map((n) => (
          <button key={n} type="button" className="btn" onClick={() => put(n)}>
            {n}
          </button>
        ))}
      </div>
      {layout.id && (
        <button type="button" className="btn start" onClick={() => api.delete(`/admin/layouts/${layout.id}`).then(done("모양을 지웠습니다"), fail)}>
          모양 지우기
        </button>
      )}
    </Dialog>
  );
}

function ProgramDialog({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  if (key)
    return (
      <Dialog title="열쇠 전하기" onClose={onClose}>
        <p>{name}</p>
        <p className="secret" style={{ overflowWrap: "anywhere" }}>
          {key}
        </p>
        <p className="state look">창을 닫으면 다시 볼 수 없습니다</p>
      </Dialog>
    );
  return (
    <Dialog
      title="프로그램 추가"
      submit="추가"
      busy={!name.trim()}
      onSubmit={() => api.post<{ key: string }>("/admin/programs", { name }).then((r) => setKey(r.key), fail)}
      onClose={onClose}
    >
      <label className="field">
        <span>이름</span>
        <input className="input" autoFocus maxLength={40} placeholder="전자차트, 사건 관리" value={name} onChange={(e) => setName(e.target.value)} />
      </label>
    </Dialog>
  );
}
