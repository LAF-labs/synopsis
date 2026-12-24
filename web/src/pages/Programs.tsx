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
    <div className="stack">
      <section className="stack">
        <div className="head" style={{ alignItems: "center", marginBottom: 0 }}>
          <div>
            <h2>붙여넣을 글의 모양</h2>
            <p className="quiet">쓰는 프로그램의 입력 칸에 맞게 만들어 두면 모두가 골라 쓸 수 있습니다. 어떤 프로그램이든 됩니다.</p>
          </div>
          <button type="button" className="btn" onClick={() => setOpen({ layout: { name: "", body: "" } })}>
            모양 추가
          </button>
        </div>
        <ul>
          {ways?.layouts.map((x) => (
            <li key={x.id}>
              {x.name}{" "}
              <button
                type="button"
                className="btn bare small"
                aria-label={`${x.name} ${x.own ? "고치기" : "바탕으로 새로 만들기"}`}
                onClick={() => setOpen({ layout: x.own ? x : { name: `${x.name} (우리 것)`, body: x.body } })}
              >
                {x.own ? "고치기" : "바탕으로 새로 만들기"}
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section className="stack">
        <div className="head" style={{ alignItems: "center", marginBottom: 0 }}>
          <div>
            <h2>직접 받아 가는 프로그램</h2>
            <p className="quiet">
              사람이 ‘보내기’를 누른 기록만 가져가고, 7일이 지나면 지웁니다. 연결하는 방법은 docs/CONNECT.md에 있습니다.
            </p>
          </div>
          <button type="button" className="btn" onClick={() => setOpen("program")}>
            프로그램 추가
          </button>
        </div>
        {programs.length ? (
          <ul>
            {programs.map((p) => (
              <li key={p.id}>
                {p.name}, {p.seen_at ? `${moment(p.seen_at)}에 다녀감` : "아직 온 적 없음"}
                {p.waiting > 0 && `, ${p.waiting}개 기다림`}{" "}
                <button type="button" className="btn bare small" aria-label={`${p.name} 끊기`} onClick={() => setOpen({ drop: p })}>
                  끊기
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="quiet">아직 없습니다.</p>
        )}
      </section>
      {open === "program" && <ProgramDialog onClose={close} />}
      {open && open !== "program" && "layout" in open && <LayoutDialog layout={open.layout} names={ways?.names ?? []} onClose={close} />}
      {open && open !== "program" && "drop" in open && (
        <Dialog
          title={`${open.drop.name} 연결을 끊을까요?`}
          danger
          submit="끊기"
          onSubmit={() => api.delete(`/admin/programs/${open.drop.id}`).then(close, fail)}
          onClose={close}
        >
          <p>이 프로그램의 열쇠는 더 쓸 수 없고, 가져가지 않은 {open.drop.waiting}개는 지워집니다. 이미 가져간 것은 그 프로그램에 남습니다.</p>
        </Dialog>
      )}
    </div>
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
  const save = () =>
    (layout.id ? api.put(`/admin/layouts/${layout.id}`, { name, body }) : api.post("/admin/layouts", { name, body })).then(() => {
      say("모양을 저장했습니다");
      onClose();
    }, fail);
  return (
    <Dialog title={layout.id ? "모양 고치기" : "모양 추가"} submit="저장" busy={!name.trim() || !body.trim()} onSubmit={save} onClose={onClose}>
      <div className="field">
        <label htmlFor="layout-name">이름</label>
        <input id="layout-name" className="input" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="layout-body">모양</label>
        <textarea ref={box} id="layout-body" className="input" rows={9} maxLength={4000} aria-describedby="layout-hint" value={body} onChange={(e) => setBody(e.target.value)} />
        <p className="hint" id="layout-hint">
          중괄호로 묶은 이름 자리에 내용이 들어갑니다. 양식의 항목 제목도 쓸 수 있습니다. 예: <code>- {"{할 일}"}</code>이라고 적으면 할 일마다 한 줄이 됩니다. 넣을
          내용이 없는 문단은 빠집니다.
        </p>
      </div>
      <div className="row">
        {names.map((n) => (
          <button key={n} type="button" className="btn plain small" onClick={() => put(n)}>
            {n}
          </button>
        ))}
      </div>
      {layout.id && (
        <button
          type="button"
          className="btn bare small"
          onClick={() =>
            api.delete(`/admin/layouts/${layout.id}`).then(() => {
              say("모양을 지웠습니다");
              onClose();
            }, fail)
          }
        >
          이 모양 지우기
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
      <Dialog title="열쇠를 옮겨 적으세요" cancel="옮겨 적었습니다" onClose={onClose}>
        <p>
          {name}에 넣을 열쇠입니다. <strong>지금 한 번만 보입니다.</strong> 잃어버리면 연결을 끊고 새로 추가하세요.
        </p>
        <p className="secret" style={{ overflowWrap: "anywhere" }}>
          {key}
        </p>
      </Dialog>
    );
  return (
    <Dialog
      title="프로그램 추가"
      submit="열쇠 만들기"
      busy={!name.trim()}
      onSubmit={() => api.post<{ key: string }>("/admin/programs", { name }).then((r) => setKey(r.key), fail)}
      onClose={onClose}
    >
      <div className="field">
        <label htmlFor="program-name">이름</label>
        <input id="program-name" className="input" maxLength={40} aria-describedby="program-hint" value={name} onChange={(e) => setName(e.target.value)} />
        <p className="hint" id="program-hint">
          사람들이 ‘보내기’에서 보고 고를 이름입니다. 예: 전자차트, 사건 관리
        </p>
      </div>
    </Dialog>
  );
}
