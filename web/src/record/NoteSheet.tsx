import { type FormEvent, useState } from "react";
import { Menu } from "../parts/Menu";
import { AskBox } from "./Ask";
import { api } from "../api";
import { whoDue } from "../format";
import { Icon } from "../parts/Icon";
import { say } from "../parts/toast";
import type { Extra, Item, RecordData, Section } from "../types";

interface Props {
  record: RecordData;
  locked: boolean;
  sheet: number;
  onSheet: (id: number) => void;
  onNew: () => void;
  lit: Set<number>; // items
  onPick: (cites: number[], item?: number) => void;
  act: (work: Promise<unknown>, done?: string) => Promise<boolean>;
}

/** What was made of the talk. Every line can be traced, and a person signs off each one. */
export function NoteSheet({ record, locked, sheet, onSheet, onNew, lit, onPick, act }: Props) {
  const { id } = record;
  const base = `/records/${id}`;
  const other = record.sheets.find((s) => s.id === sheet);
  const { form, gist } = other ?? record;
  const items = record.items.filter((i) => i.sheet === sheet);
  const checked = items.filter((i) => i.checked_at).length;
  const doubts = items.filter((i) => !i.checked_at && i.flags.length).length;
  const easy = items.length - checked - doubts;
  const writing = other ? record.pending.includes(`sheet ${sheet}`) : record.status === "working";
  const words = record.access !== "note";
  const rewrite = () => act(api.post(`${base}/sheets/${sheet}/write`));
  return (
    <>
      {(record.sheets.length > 0 || !locked) && (
        <div className="papers">
          {[{ id: 0, form: record.form }, ...record.sheets].map((s) => (
            <button key={s.id} type="button" aria-pressed={s.id === sheet} onClick={() => onSheet(s.id)}>
              {s.form.name}
            </button>
          ))}
          {!locked && (
            <button type="button" className="new" onClick={onNew}>
              <Icon name="plus" size={16} /> 문서 만들기
            </button>
          )}
          {other && !locked && (
            <Menu label={<Icon name="more" size={18} />} name="이 문서" className="btn bare small">
              <button type="button" onClick={rewrite}>
                다시 쓰기
              </button>
              <button
                type="button"
                className="danger"
                onClick={async () => {
                  if (await act(api.delete(`${base}/sheets/${sheet}`), "문서를 지웠습니다")) onSheet(0);
                }}
              >
                이 문서 지우기
              </button>
            </Menu>
          )}
        </div>
      )}
      {other && !writing && (other.error || !!other.stale) && (
        <div className={other.error ? "notice bad" : "notice"}>
          <p>{other.error ? `문서를 쓰지 못했습니다. ${other.error}` : "원문을 고쳤습니다. 이 문서는 고치기 전에 쓴 것입니다."}</p>
          {!locked && (
            <button type="button" className="btn plain small" onClick={rewrite}>
              다시 쓰기
            </button>
          )}
        </div>
      )}
      {gist && <p className="gist">{gist}</p>}
      {writing && (
        <p className="notice calm" role="status">
          {other ? "문서를 쓰는 중입니다. 다른 문서를 보고 있어도 됩니다." : "원문을 읽고 정리하는 중입니다. 원문은 먼저 볼 수 있습니다."}
        </p>
      )}
      {!other && record.pending.includes("listen") && (
        <p className="notice calm" role="status">
          잘못 들은 숫자가 없는지 다시 듣는 중입니다. 다르게 들리는 숫자가 있으면 그 줄에 표시합니다.
        </p>
      )}
      {!other && record.unheard && words && (
        <div className="notice">
          <p>숫자를 다시 들어 보지 못한 기록입니다. 용량, 금액, 날짜는 소리로 확인해 주세요.</p>
          {!locked && (
            <button type="button" className="btn plain small" onClick={() => act(api.post(`${base}/listen`))}>
              숫자 다시 듣기
            </button>
          )}
        </div>
      )}
      {items.length > 0 && (
        <div className="checkbar">
          <span>
            {checked === items.length ? (
              <strong>모두 확인했습니다</strong>
            ) : (
              <>
                <strong className="num">
                  {items.length}줄 중 {checked}줄 확인
                </strong>
                {doubts > 0 && <span className="doubtful">, 꼭 볼 줄 {doubts}</span>}
              </>
            )}
          </span>
          {!locked && easy > 0 && (
            <button type="button" className="btn plain small" onClick={() => act(api.post(`/records/${id}/check-all?sheet=${sheet}`))}>
              표시 없는 {easy}줄 확인함
            </button>
          )}
          <div className="bar" aria-hidden="true">
            <i style={{ width: `${(checked / items.length) * 100}%` }} />
          </div>
        </div>
      )}
      {form.sections.map((s) => (
        <Part key={`${sheet}-${s.key}`} section={s} {...{ record, locked, sheet, items, writing, lit, onPick, act }} />
      ))}
      {words && record.status === "ready" && record.utterances.length > 0 && (
        <AskBox
          title="이 대화에 묻기"
          about="원문에 나온 말로만 답하고, 근거를 함께 보여 줍니다."
          answers={record.questions}
          onAsk={(question) => act(api.post(`${base}/ask`, { question }))}
          onPick={onPick}
          onDelete={locked ? undefined : (q) => act(api.delete(`${base}/questions/${q}`))}
        />
      )}
    </>
  );
}

function Part({ section, record, locked, sheet, items: all, writing, lit, onPick, act }: Omit<Props, "onSheet" | "onNew"> & {
  section: Section;
  items: Item[];
  writing: boolean;
}) {
  const [adding, setAdding] = useState(false);
  const items = all.filter((i) => i.section === section.key);
  const copy = async () => {
    const lines = items.map((i) => [i.extra.when, i.text, whoDue(i.extra) && `(${whoDue(i.extra)})`].filter(Boolean).join(" "));
    try {
      await navigator.clipboard.writeText(lines.map((l) => `- ${l}`).join("\n"));
      say(`‘${section.title}’ 칸을 복사했습니다`);
      void api.post(`/records/${record.id}/copied`).catch(() => {});
    } catch {
      say("복사하지 못했습니다. 글을 직접 골라 복사해 주세요.");
    }
  };
  return (
    <section className="part">
      <header>
        <h2>{section.title}</h2>
        <div>
          {items.length > 0 && (
            <button type="button" className="btn bare small" aria-label={`${section.title} 복사`} onClick={copy}>
              <Icon name="copy" size={18} />
            </button>
          )}
          {!locked && (
            <button type="button" className="btn bare small" aria-label={`${section.title}에 줄 더하기`} onClick={() => setAdding(true)}>
              <Icon name="plus" size={18} />
            </button>
          )}
        </div>
      </header>
      {items.length > 0 && (
        <ul className="plain-list">
          {items.map((i) => (
            <Row key={i.id} item={i} section={section} recordId={record.id} on={lit.has(i.id)} {...{ locked, onPick, act }} />
          ))}
        </ul>
      )}
      {!items.length && !adding && <p className="nothing">{writing ? "정리하는 중" : "나온 말이 없습니다"}</p>}
      {adding && (
        <div className="item">
          <span />
          <Editor
            section={section}
            text=""
            extra={{}}
            onCancel={() => setAdding(false)}
            onSave={async (text, extra) => {
              const body = { sheet, section: section.key, text, extra };
              if (await act(api.post(`/records/${record.id}/items`, body))) setAdding(false);
            }}
          />
        </div>
      )}
    </section>
  );
}

function Row({ item, section, recordId, on, locked, onPick, act }: {
  item: Item;
  section: Section;
  recordId: string;
  on: boolean;
} & Pick<Props, "locked" | "onPick" | "act">) {
  const [editing, setEditing] = useState(false);
  const path = `/records/${recordId}/items/${item.id}`;
  const meta = whoDue(item.extra);
  const doubts = item.checked_at ? [] : item.flags;
  return (
    <li className={on ? "item lit" : "item"} id={`i${item.id}`}>
      <input
        type="checkbox"
        aria-label="확인함"
        title={item.checked_at ? `${item.checked_by ?? ""} 확인함` : "원문과 맞으면 누르세요"}
        checked={!!item.checked_at}
        disabled={locked}
        onChange={(e) => act(api.patch(path, { checked: e.target.checked }))}
      />
      {editing ? (
        <Editor
          section={section}
          text={item.text}
          extra={item.extra}
          onCancel={() => setEditing(false)}
          onDelete={() => act(api.delete(path), "줄을 뺐습니다")}
          onSave={async (text, extra) => {
            if (await act(api.patch(path, { text, extra }))) setEditing(false);
          }}
        />
      ) : (
        <>
          <button type="button" className="text" aria-pressed={on} title="근거가 된 말 보기" onClick={() => onPick(item.cites, item.id)}>
            {item.extra.when && <span className="when">{item.extra.when}</span>}
            <span>{item.text}</span>
            {meta && <small className="meta"> {meta}</small>}
          </button>
          <div className="side">
            {!locked && (
              <button type="button" className="btn bare small" aria-label="고치기" onClick={() => setEditing(true)}>
                <Icon name="pen" size={18} />
              </button>
            )}
          </div>
          {doubts.map((f) => (
            <p key={f} className="doubt">
              {f}
            </p>
          ))}
        </>
      )}
    </li>
  );
}

function Editor({ section, text, extra, onSave, onCancel, onDelete }: {
  section: Section;
  text: string;
  extra: Extra;
  onSave: (text: string, extra: Extra) => void;
  onCancel: () => void;
  onDelete?: () => void;
}) {
  const [words, setWords] = useState(text);
  const [more, setMore] = useState<Extra>(extra);
  const save = (e: FormEvent) => {
    e.preventDefault();
    if (words.trim()) onSave(words.trim(), more);
  };
  const box = (key: keyof Extra, name: string) => (
    <label className="field" key={key}>
      <span className="small quiet">{name}</span>
      <input className="input" maxLength={200} value={more[key] ?? ""} onChange={(e) => setMore({ ...more, [key]: e.target.value })} />
    </label>
  );
  return (
    <form className="edit" onSubmit={save} onKeyDown={(e) => e.key === "Escape" && onCancel()}>
      {section.shape === "timeline" && box("when", "언제")}
      <textarea className="input" aria-label="내용" autoFocus required maxLength={4000} value={words} onChange={(e) => setWords(e.target.value)} />
      {section.shape === "tasks" && (
        <div className="pair">
          {box("who", "맡은 사람")}
          {box("due", "기한")}
        </div>
      )}
      <div className="row">
        <button className="btn small">저장</button>
        <button type="button" className="btn plain small" onClick={onCancel}>
          취소
        </button>
        {onDelete && (
          <button type="button" className="btn bare small danger" onClick={onDelete}>
            이 줄 빼기
          </button>
        )}
      </div>
    </form>
  );
}
