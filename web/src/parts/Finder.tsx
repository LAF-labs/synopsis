import { type ReactNode, useEffect, useRef, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { clock, heading } from "../format";
import { go } from "../router";
import type { Entry } from "../types";
import { Icon, type IconName } from "./Icon";
import { useShelf } from "./Shell";
import { fail } from "./toast";

interface Way {
  key: string;
  icon: IconName;
  name: ReactNode;
  more?: ReactNode;
  href: string;
}

/** Marks the words that were looked for. */
function Marked({ text, query }: { text: string; query: string }) {
  const words = query.split(/\s+/).filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) return text;
  const parts = text.split(new RegExp(`(${words.join("|")})`, "gi"));
  return parts.map((p, i) => (i % 2 ? <mark key={i}>{p}</mark> : p));
}

/** One box to reach every record, folder and page. Arrows and Enter are enough. */
export function Finder({ onClose }: { onClose: () => void }) {
  const { user } = useHere();
  const { folders, forms } = useShelf();
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<{ query: string; list: Entry[] } | null>(null);
  const [at, setAt] = useState(0);
  const q = query.trim();

  useEffect(() => dialog.current?.showModal(), []);
  useEffect(() => {
    let live = true;
    const wait = setTimeout(
      () => api.get<Entry[]>(`/records?q=${encodeURIComponent(q)}`).then((list) => live && (setFound({ query: q, list }), setAt(0)), fail),
      q ? 180 : 0,
    );
    return () => {
      live = false;
      clearTimeout(wait);
    };
  }, [q]);

  const has = (name: string) => q.split(/\s+/).every((w) => name.toLowerCase().includes(w.toLowerCase()));
  const pages: Way[] = [
    ["/ask", "기록에 묻기", "ask"],
    ["/forms", "양식", "form"],
    ["/words", "낱말", "word"],
    ["/trash", "휴지통", "trash"],
    ...(user.role === "admin" ? [["/admin", "관리", "tune"]] : []),
  ].map(([href, name, icon]) => ({ key: href!, href: href!, name, icon: icon as IconName }));
  const begin: Way[] = forms.map((f) => ({ key: `new${f.id}`, icon: "new", href: `/new/${f.id}`, name: `새 기록: ${f.name}` }));
  const records: Way[] = (found?.list ?? []).slice(0, q ? 20 : 6).map((r) => ({
    key: r.id,
    icon: "list",
    href: r.hit ? `/record/${r.id}#u${r.hit.id}` : `/record/${r.id}`,
    name: <Marked text={r.title} query={found?.query ?? ""} />,
    more: r.hit ? (
      <>
        <span className="num">{clock(r.hit.start_ms)}</span> <Marked text={r.hit.text} query={found?.query ?? ""} />
      </>
    ) : (
      heading(r.recorded_at)
    ),
  }));
  const groups: [string, Way[]][] = q
    ? [
        ["기록", records],
        ["폴더", (folders ?? []).filter((f) => has(f.name)).map((f) => ({ key: f.id, icon: "folder", href: `/folder/${f.id}`, name: f.name }))],
        ["바로 가기", [...begin, ...pages].filter((w) => has(String(w.name)))],
        ["묻기", q.length > 1 ? [{ key: "ask", icon: "ask", href: `/ask?q=${encodeURIComponent(q)}`, name: `‘${q}’ 기록에 묻기` }] : []],
      ]
    : [["최근 기록", records]];
  const all = groups.flatMap(([, ways]) => ways);
  const now = Math.min(at, all.length - 1);
  const take = (w?: Way) => {
    if (!w) return;
    onClose();
    go(w.href);
  };
  const move = (by: number) => {
    const to = (now + by + all.length) % Math.max(1, all.length);
    setAt(to);
    document.getElementById(`way${to}`)?.scrollIntoView({ block: "nearest" });
  };
  let n = -1;
  return (
    <dialog
      ref={dialog}
      className="finder"
      aria-label="찾기"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="inside">
        <div className="bar">
          <Icon name="search" />
          <input
            type="search"
            autoFocus
            role="combobox"
            aria-expanded="true"
            aria-controls="ways"
            aria-activedescendant={all.length ? `way${now}` : undefined}
            aria-label="찾을 말"
            placeholder="찾기"
            maxLength={100}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return;
              if (e.key === "ArrowDown") move(1);
              else if (e.key === "ArrowUp") move(-1);
              else if (e.key === "Enter") {
                // What is on the screen may still belong to the letters before.
                if (found?.query === q) take(all[now]);
              } else return;
              e.preventDefault();
            }}
          />
          <button type="button" className="btn icon" aria-label="닫기" onClick={onClose}>
            <Icon name="close" />
          </button>
        </div>
        <div id="ways" role="listbox" aria-label="찾은 것" className="ways">
          {groups.map(
            ([name, ways]) =>
              ways.length > 0 && (
                <div key={name} role="group" aria-label={name}>
                  <h3 className="small dim">{name}</h3>
                  {ways.map((w) => {
                    n++;
                    const i = n;
                    return (
                      <div
                        key={w.key}
                        id={`way${i}`}
                        role="option"
                        aria-selected={i === now}
                        onPointerMove={(e) => i !== now && (e.movementX || e.movementY) && setAt(i)} // moved itself, not the list under it
                        onClick={() => take(w)}
                      >
                        <Icon name={w.icon} />
                        <span>{w.name}</span>
                        {w.more && <span className="small dim">{w.more}</span>}
                      </div>
                    );
                  })}
                </div>
              ),
          )}
          {q && found?.query === q && !records.length && <p className="none dim">기록 없음</p>}
        </div>
      </div>
    </dialog>
  );
}
