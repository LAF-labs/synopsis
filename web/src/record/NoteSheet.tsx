import { type FormEvent, useMemo, useState } from "react";
import { Menu } from "../parts/Menu";
import { api } from "../api";
import { clock, whoDue } from "../format";
import { Icon } from "../parts/Icon";
import { fail, say } from "../parts/toast";
import type { Extra, Item, RecordData, Section } from "../types";

type Act = (work: Promise<unknown>, done?: string) => Promise<boolean>;
interface Props {
  record: RecordData;
  locked: boolean;
  sheet: number;
  lit: Set<number>; // items
  onPick: (cites: number[], item?: number) => void;
  onPlay?: (ms: number) => void;
  act: Act;
}

/** The papers made from this talk, and the way to ask about it. */
export function Papers({ record, locked, sheet, asking, askable, onSheet, onAsk, onNew, act }: {
  asking: boolean;
  askable: boolean;
  onSheet: (id: number) => void;
  onAsk: () => void;
  onNew: () => void;
} & Pick<Props, "record" | "locked" | "sheet" | "act">) {
  const base = `/records/${record.id}/sheets/${sheet}`;
  return (
    <div className="papers tabs">
      {[{ id: 0, form: record.form }, ...record.sheets].map((s) => (
        <button key={s.id} type="button" aria-pressed={!asking && s.id === sheet} onClick={() => onSheet(s.id)}>
          {s.form.name}
        </button>
      ))}
      {askable && (
        <button type="button" className="asks" aria-label="이 대화에 묻기" aria-pressed={asking} onClick={onAsk}>
          묻기
        </button>
      )}
      <div className="push">
        {!!sheet && !asking && !locked && (
          <Menu label={<Icon name="more" />} name="이 문서">
            <button type="button" onClick={() => act(api.post(`${base}/write`))}>
              다시 쓰기
            </button>
            <button
              type="button"
              className="danger"
              onClick={async () => {
                if (await act(api.delete(base), "문서를 지웠습니다")) onSheet(0);
              }}
            >
              문서 지우기
            </button>
          </Menu>
        )}
        {!locked && askable && (
          <button type="button" className="btn icon" aria-label="문서 만들기" title="문서 만들기" onClick={onNew}>
            <Icon name="plus" />
          </button>
        )}
      </div>
    </div>
  );
}

/** What was made of the talk. Every line can be traced, and a person signs off each one. */
export function NoteSheet({ record, locked, sheet, lit, onPick, onPlay, act }: Props) {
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
  const starts = useMemo(() => new Map(record.utterances.map((u) => [u.id, u.start_ms])), [record.utterances]);
  return (
    <>
      {other && !writing && (other.error || !!other.stale) && (
        <div className="notice">
          <p className={other.error ? "state fail" : "state look"}>{other.error ? `문서를 쓰지 못했습니다. ${other.error}` : "원문을 고치기 전에 쓴 문서입니다"}</p>
          {!locked && (
            <button type="button" className="btn" onClick={rewrite}>
              다시 쓰기
            </button>
          )}
        </div>
      )}
      {writing && (
        <p className="state busy" role="status">
          {other ? "쓰는 중" : "정리하는 중"}
        </p>
      )}
      {!other && record.pending.includes("listen") && (
        <p className="state busy" role="status">
          숫자를 다시 듣는 중
        </p>
      )}
      {!other && record.unheard && words && (
        <div className="notice">
          <p className="state look">용량, 금액, 날짜는 소리로 확인해 주세요</p>
          {!locked && (
            <button type="button" className="btn" onClick={() => act(api.post(`${base}/listen`))}>
              숫자 다시 듣기
            </button>
          )}
        </div>
      )}
      {checked < items.length && (
        <div className="checkbar">
          <span className="num" aria-label={`${items.length}줄 중 ${checked}줄 확인`}>
            {checked}/{items.length}
          </span>
          {doubts > 0 && <span className="state look">꼭 볼 줄 {doubts}</span>}
          {!locked && easy > 0 && (
            <button type="button" className="btn" onClick={() => act(api.post(`/records/${id}/check-all?sheet=${sheet}`))}>
              나머지 {easy}줄 확인
            </button>
          )}
        </div>
      )}
      {gist && <p className="gist">{gist}</p>}
      {form.sections.map((s) => (
        <Part key={`${sheet}-${s.key}`} section={s} {...{ record, locked, sheet, items, writing, lit, onPick, onPlay, starts, act }} />
      ))}
    </>
  );
}

function Part({ section, record, locked, sheet, items: all, writing, lit, onPick, onPlay, starts, act }: Props & {
  starts: Map<number, number>;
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
      say("복사했습니다");
      void api.post(`/records/${record.id}/copied`).catch(fail);
    } catch {
      say("복사하지 못했습니다. 글을 직접 골라 복사해 주세요");
    }
  };
  return (
    <section className="part">
      <header>
        <h2>{section.title}</h2>
        {!items.length && !adding && !writing && <span className="dim">없음</span>}
        <div className="push">
          {items.length > 0 && (
            <button type="button" className="btn icon copy" aria-label={`${section.title} 복사`} onClick={copy}>
              <Icon name="copy" />
            </button>
          )}
          {!locked && (
            <button type="button" className="btn icon" aria-label={`${section.title}에 줄 더하기`} onClick={() => setAdding(true)}>
              <Icon name="plus" />
            </button>
          )}
        </div>
      </header>
      {items.length > 0 && (
        <ul>
          {items.map((i) => (
            <Row key={i.id} item={i} section={section} recordId={record.id} on={lit.has(i.id)} {...{ locked, onPick, onPlay, starts, act }} />
          ))}
        </ul>
      )}
      {!items.length && writing && <div className="bone" aria-hidden="true" />}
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

function Row({ item, section, recordId, on, locked, onPick, onPlay, starts, act }: {
  starts: Map<number, number>;
  item: Item;
  section: Section;
  recordId: string;
  on: boolean;
} & Pick<Props, "locked" | "onPick" | "onPlay" | "act">) {
  const [editing, setEditing] = useState(false);
  const path = `/records/${recordId}/items/${item.id}`;
  const meta = whoDue(item.extra);
  const from = item.cites.map((c) => starts.get(c)).find((ms) => ms !== undefined);
  const doubts = item.checked_at ? [] : item.flags;
  return (
    <li className={["item", on && "lit", item.checked_at && "checked"].filter(Boolean).join(" ")} id={`i${item.id}`}>
      <input
        type="checkbox"
        aria-label="확인함"
        title={item.checked_at ? `${item.checked_by ?? ""} 확인함` : undefined}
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
          <button type="button" className="text" aria-pressed={on} onClick={() => onPick(item.cites, item.id)}>
            {item.extra.when && <span className="when">{item.extra.when} </span>}
            <span>{item.text}</span>
            {meta && <span className="small dim"> {meta}</span>}
          </button>
          {!locked && (
            <button type="button" className="btn icon pen" aria-label="고치기" onClick={() => setEditing(true)}>
              <Icon name="pen" />
            </button>
          )}
          {onPlay && from !== undefined && (
            <button type="button" className="cite num" aria-label={`${clock(from)}부터 듣기`} onClick={() => onPlay(from)}>
              {clock(from)}
            </button>
          )}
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
      <span>{name}</span>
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
        <button className="btn">저장</button>
        <button type="button" className="btn" onClick={onCancel}>
          취소
        </button>
        {onDelete && (
          <button type="button" className="btn danger" onClick={onDelete}>
            빼기
          </button>
        )}
      </div>
    </form>
  );
}
