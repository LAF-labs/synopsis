import { useState } from "react";
import { api } from "../api";
import { Bar, Choice } from "../parts/Bar";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { Menu } from "../parts/Menu";
import { useShelf } from "../parts/Shell";
import { fail, say } from "../parts/toast";
import type { Form, Section, Shape } from "../types";

type Draft = Pick<Form, "name" | "about" | "shared" | "tone"> & { id?: string; roles: string; sections: (Omit<Section, "key"> & { key: string })[] };

const SHAPES: Record<Shape, string> = { list: "목록", tasks: "할 일", timeline: "시간순" };
let made = 0;
const blank = () => ({ key: `new${made++}`, title: "", guide: "", shape: "list" as Shape });

export function FormsPage() {
  const { forms, reload } = useShelf();
  const [draft, setDraft] = useState<Draft | null>(null);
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
          if (changed) reload();
        }}
      />
    );
  return (
    <main className="main">
      <Bar title="양식">
        <button
          type="button"
          className="btn main-action"
          onClick={() => setDraft({ name: "", about: "", tone: "note", shared: false, roles: "", sections: [blank()] })}
        >
          새 양식
        </button>
      </Bar>
      <div className="body">
        {forms.map((f) => (
          <button key={f.id} type="button" className="entry" onClick={() => open(f, !f.mine)}>
            <span className="name">{f.name}</span>
            <span className="more dim">{f.sections.map((s) => s.title).join(", ")}</span>
            <span className="small dim">{f.builtin ? "" : f.mine ? (f.shared ? "모두에게 보임" : "") : f.owner_name}</span>
          </button>
        ))}
      </div>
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
    <main className="main">
      <Bar title={now.id ? "양식 고치기" : "새 양식"}>
        {now.id && (
          <Menu label={<Icon name="more" />} name="양식 메뉴">
            <button type="button" className="danger" onClick={() => setDeleting(true)}>
              양식 지우기
            </button>
          </Menu>
        )}
        <button type="button" className="btn" onClick={() => onClose(false)}>
          취소
        </button>
        <button className="btn main-action" form="form">
          저장
        </button>
      </Bar>
      <div className="body">
        <form
          id="form"
          className="form page"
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
            <span>말투</span>
            <Choice
              name="말투"
              value={now.tone}
              options={[
                ["note", "기록 (~함)"],
                ["letter", "상대에게 줄 글 (~합니다)"],
              ]}
              onChange={(tone) => set({ tone })}
            />
          </div>
          <div className="field">
            <label htmlFor="roles">말하는 사람</label>
            <input id="roles" className="input" placeholder="상담사, 내담자" value={now.roles} onChange={(e) => set({ roles: e.target.value })} />
          </div>
          <div className="field">
            <span>칸</span>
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
                  <Menu label={<Icon name="more" />} name={`${i + 1}번째 칸 메뉴`}>
                    <button type="button" disabled={!i} onClick={() => move(i, -1)}>
                      위로
                    </button>
                    <button type="button" disabled={i === now.sections.length - 1} onClick={() => move(i, 1)}>
                      아래로
                    </button>
                    <button type="button" disabled={now.sections.length === 1} onClick={() => set({ sections: now.sections.filter((_, n) => n !== i) })}>
                      빼기
                    </button>
                  </Menu>
                  <textarea
                    className="input"
                    aria-label={`${i + 1}번째 칸에 넣을 것`}
                    placeholder="넣을 것"
                    rows={2}
                    maxLength={300}
                    value={s.guide}
                    onChange={(e) => change(i, { guide: e.target.value })}
                  />
                </li>
              ))}
            </ol>
            {now.sections.length < 12 && (
              <button type="button" className="btn start" onClick={() => set({ sections: [...now.sections, blank()] })}>
                <Icon name="plus" /> 칸 더하기
              </button>
            )}
          </div>
          <label className="tick">
            <input type="checkbox" checked={now.shared} onChange={(e) => set({ shared: e.target.checked })} />
            <span>모두에게 보이기</span>
          </label>
        </form>
      </div>
      {deleting && (
        <Dialog title="양식을 지울까요?" danger submit="양식 지우기" onSubmit={remove} onClose={() => setDeleting(false)}>
          <p>이 양식으로 이미 만든 기록은 그대로 남습니다.</p>
        </Dialog>
      )}
    </main>
  );
}
