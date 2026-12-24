import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { fail, say } from "../parts/toast";
import type { Form, Section, Shape } from "../types";

type Draft = Pick<Form, "name" | "about" | "shared" | "tone"> & { id?: string; roles: string; sections: (Omit<Section, "key"> & { key: string })[] };

const SHAPES: Record<Shape, string> = { list: "줄글 목록", tasks: "할 일 (누가, 언제까지)", timeline: "시간순 (언제)" };
let made = 0;
const blank = () => ({ key: `new${made++}`, title: "", guide: "", shape: "list" as Shape });

export function FormsPage() {
  const [forms, setForms] = useState<Form[]>([]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const load = useCallback(() => api.get<Form[]>("/templates").then(setForms, fail), []);
  useEffect(() => void load(), [load]);
  const open = (f: Form, copy: boolean) =>
    setDraft({
      id: copy ? undefined : f.id,
      name: copy ? `${f.name} (우리 것)` : f.name,
      about: f.about,
      tone: f.tone,
      shared: copy ? false : f.shared,
      roles: f.roles.join(", "),
      sections: f.sections,
    });
  if (draft)
    return (
      <Editor
        draft={draft}
        onClose={(changed) => {
          setDraft(null);
          if (changed) void load();
        }}
      />
    );
  return (
    <main className="wrap slim">
      <div className="head">
        <div>
          <h1>양식</h1>
          <p className="quiet">대화를 어떤 칸으로 나눠 정리할지 정합니다.</p>
        </div>
        <button type="button" className="btn" onClick={() => setDraft({ name: "", about: "", tone: "note", shared: false, roles: "", sections: [blank()] })}>
          새 양식
        </button>
      </div>
      <ul className="plain-list sheet">
        {forms.map((f) => (
          <li key={f.id} className="listed">
            <div>
              <h2>{f.name}</h2>
              {f.about && <p>{f.about}</p>}
              <p className="quiet small">{f.sections.map((s) => s.title).join(", ")}</p>
              {!f.builtin && (
                <p className="quiet small">{f.mine ? (f.shared ? "내가 만듦, 모두에게 보임" : "내가 만듦, 나만 씀") : `${f.owner_name}님이 만듦`}</p>
              )}
            </div>
            <button type="button" className="btn plain small" onClick={() => open(f, !f.mine)}>
              {f.mine ? "고치기" : "베껴서 고치기"}
            </button>
          </li>
        ))}
      </ul>
    </main>
  );
}

function Editor({ draft, onClose }: { draft: Draft; onClose: (changed: boolean) => void }) {
  const [now, setNow] = useState(draft);
  const [deleting, setDeleting] = useState(false);
  const set = (part: Partial<Draft>) => setNow({ ...now, ...part });
  const change = (i: number, part: Partial<Section>) => set({ sections: now.sections.map((s, n) => (n === i ? { ...s, ...part } : s)) });
  const move = (i: number, by: number) => {
    const all = [...now.sections];
    const [one] = all.splice(i, 1);
    if (one) all.splice(i + by, 0, one);
    set({ sections: all });
  };
  const save = () => {
    const body = {
      name: now.name,
      about: now.about,
      tone: now.tone,
      shared: now.shared,
      roles: now.roles.split(",").map((r) => r.trim()).filter(Boolean),
      sections: now.sections.map(({ title, guide, shape }) => ({ title, guide, shape })),
    };
    (now.id ? api.put(`/templates/${now.id}`, body) : api.post("/templates", body)).then(() => {
      say("양식을 저장했습니다");
      onClose(true);
    }, fail);
  };
  const remove = () =>
    api.delete(`/templates/${now.id}`).then(() => {
      say("양식을 지웠습니다");
      onClose(true);
    }, fail);
  return (
    <main className="wrap slim">
      <div className="head">
        <h1>{now.id ? "양식 고치기" : "새 양식"}</h1>
      </div>
      <form
        className="sheet stack"
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <div className="field">
          <label htmlFor="name">이름</label>
          <input id="name" className="input" required maxLength={40} value={now.name} onChange={(e) => set({ name: e.target.value })} />
        </div>
        <div className="field">
          <label htmlFor="about">한 줄 설명</label>
          <input id="about" className="input" maxLength={80} value={now.about} onChange={(e) => set({ about: e.target.value })} />
        </div>
        <fieldset className="field">
          <legend>말투</legend>
          <div className="choices">
            {(
              [
                ["note", "기록 (~함, ~임)"],
                ["letter", "상대가 읽을 글 (~합니다, ~하세요)"],
              ] as const
            ).map(([value, name]) => (
              <label key={value} className="choice">
                <input type="radio" name="tone" checked={now.tone === value} onChange={() => set({ tone: value })} />
                <span>{name}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="field">
          <label htmlFor="roles">말하는 사람의 역할</label>
          <input id="roles" className="input" placeholder="예: 상담사, 내담자" value={now.roles} onChange={(e) => set({ roles: e.target.value })} />
          <p className="hint">쉼표로 나눕니다. 적어 두면 누가 어떤 역할인지 알아서 제안합니다.</p>
        </div>
        <div className="field">
          <span className="label">칸</span>
          <p className="hint">설명을 자세히 적을수록 알맞은 내용이 들어갑니다. 넣지 말아야 할 것도 적어 두면 좋습니다.</p>
          <ol className="sections-edit">
            {now.sections.map((s, i) => (
              <li key={s.key}>
                <input
                  className="input"
                  aria-label={`${i + 1}번째 칸 이름`}
                  placeholder="칸 이름"
                  required
                  maxLength={40}
                  value={s.title}
                  onChange={(e) => change(i, { title: e.target.value })}
                />
                <select className="input" aria-label="모양" value={s.shape} onChange={(e) => change(i, { shape: e.target.value as Shape })}>
                  {Object.entries(SHAPES).map(([value, name]) => (
                    <option key={value} value={value}>
                      {name}
                    </option>
                  ))}
                </select>
                <div className="row" style={{ flexWrap: "nowrap", gap: 0 }}>
                  <button type="button" className="btn bare small" aria-label="위로" disabled={!i} onClick={() => move(i, -1)}>
                    <Icon name="up" size={18} />
                  </button>
                  <button type="button" className="btn bare small" aria-label="아래로" disabled={i === now.sections.length - 1} onClick={() => move(i, 1)}>
                    <Icon name="down" size={18} />
                  </button>
                  <button
                    type="button"
                    className="btn bare small"
                    aria-label="칸 빼기"
                    disabled={now.sections.length === 1}
                    onClick={() => set({ sections: now.sections.filter((_, n) => n !== i) })}
                  >
                    <Icon name="close" size={18} />
                  </button>
                </div>
                <textarea
                  className="input"
                  aria-label="이 칸에 넣을 것"
                  placeholder="이 칸에 넣을 것"
                  maxLength={300}
                  value={s.guide}
                  onChange={(e) => change(i, { guide: e.target.value })}
                />
              </li>
            ))}
          </ol>
          {now.sections.length < 12 && (
            <div>
              <button type="button" className="btn plain small" onClick={() => set({ sections: [...now.sections, blank()] })}>
                <Icon name="plus" size={16} /> 칸 더하기
              </button>
            </div>
          )}
        </div>
        <label className="tick">
          <input type="checkbox" checked={now.shared} onChange={(e) => set({ shared: e.target.checked })} />
          <span>함께 쓰는 사람 모두에게 보이기</span>
        </label>
        <div className="row">
          <button className="btn">저장</button>
          <button type="button" className="btn plain" onClick={() => onClose(false)}>
            취소
          </button>
          {now.id && (
            <button type="button" className="btn bare danger" style={{ marginLeft: "auto" }} onClick={() => setDeleting(true)}>
              양식 지우기
            </button>
          )}
        </div>
      </form>
      {deleting && (
        <Dialog title="양식을 지울까요?" danger submit="양식 지우기" onSubmit={remove} onClose={() => setDeleting(false)}>
          <p>이 양식으로 이미 만든 기록은 그대로 남습니다.</p>
        </Dialog>
      )}
    </main>
  );
}
