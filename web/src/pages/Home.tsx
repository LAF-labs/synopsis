import { useEffect, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { clock, day, length, time } from "../format";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { MiniLanes } from "../parts/Lanes";
import { Menu } from "../parts/Menu";
import { useShelf } from "../parts/Shell";
import { fail, say } from "../parts/toast";
import { Link } from "../router";
import { FolderDialog } from "../record/dialogs";
import type { Entry, RecordData } from "../types";
import { FolderBar, FolderForm, FolderPeople } from "./folders";

const unchecked = (r: Entry) => r.status === "ready" && r.checked < r.items;

export function HomePage({ trash, folderId }: { trash: boolean; folderId: string }) {
  const { folders, forms, reload, open: openAround, lists } = useShelf();
  const [open, setOpen] = useState<"" | "change" | "people">("");
  const folder = folders?.find((f) => f.id === folderId);
  const { settings } = useHere();
  const [query, setQuery] = useState("");
  const [left, setLeft] = useState(false); // only what still needs a person
  const place = trash ? "trash" : folderId;
  const [list, setList] = useState<Entry[] | null>(lists.get(place) ?? null);
  const [turn, setTurn] = useState(0);
  const [doomed, setDoomed] = useState<Entry | null>(null);
  const [filing, setFiling] = useState<RecordData | null>(null);
  const busy = list?.some((r) => r.status === "working");
  const again = () => setTurn((n) => n + 1);

  useEffect(() => {
    setList(lists.get(place) ?? null);
    setLeft(false);
    setQuery("");
  }, [place, lists]);
  useEffect(() => {
    let live = true;
    const address = `/records?q=${encodeURIComponent(query)}${trash ? "&trash=true" : ""}${folderId ? `&folder=${folderId}` : ""}`;
    const load = () =>
      api.get<Entry[]>(address).then((r) => {
        if (!live) return;
        setList(r);
        if (!query) lists.set(place, r);
      }, fail);
    const wait = setTimeout(load, query ? 250 : 0);
    const timer = busy ? setInterval(load, 4000) : 0;
    return () => {
      live = false;
      clearTimeout(wait);
      clearInterval(timer);
    };
  }, [query, trash, folderId, place, lists, busy, turn]);

  const days = new Map<string, Entry[]>();
  const waiting = trash ? 0 : (list ?? []).filter(unchecked).length;
  const only = left && waiting > 0; // the last one was checked: show everything again
  for (const r of (list ?? []).filter((r) => !only || unchecked(r))) {
    const key = day(r.recorded_at);
    days.set(key, [...(days.get(key) ?? []), r]);
  }
  const restore = (r: Entry) =>
    api.post(`/records/${r.id}/restore`).then(() => {
      say("기록을 되살렸습니다");
      again();
    }, fail);
  const destroy = () =>
    api.delete(`/records/${doomed?.id}?forever=true`).then(() => {
      say("완전히 지웠습니다");
      setDoomed(null);
      again();
    }, fail);
  const discard = (r: Entry) =>
    api.delete(`/records/${r.id}`).then(() => {
      again();
      say("휴지통에 넣었습니다", () => void api.post(`/records/${r.id}/restore`).then(again, fail));
    }, fail);
  const file = (id: string) => api.get<RecordData>(`/records/${id}`).then(setFiling, fail);

  return (
    <main className="wrap">
      {!trash && (
        <section aria-labelledby="starts">
          <h2 id="starts">어떤 대화를 기록할까요?</h2>
          <div className="starts">
            {forms.map((f) => (
              <Link key={f.id} href={`/new/${f.id}${folder ? `?folder=${folder.id}` : ""}`}>
                <strong>{f.name}</strong>
                <span>{f.about}</span>
              </Link>
            ))}
          </div>
        </section>
      )}
      {!trash && folders && <FolderBar folders={folders} at={folderId} onNew={() => openAround("folder")} />}
      <div className="head shelf-head">
        <div>
          <h1>{trash ? "휴지통" : folder ? folder.name : "지난 기록"}</h1>
          {folder?.about && <p className="quiet">{folder.about}</p>}
          {folder && folder.access !== "own" && <p className="quiet small">{folder.owner_name}님의 폴더</p>}
          {trash && <p className="quiet">지운 지 {settings.trash_days}일이 지나면 완전히 사라집니다.</p>}
        </div>
        {folder && (
          <div className="row">
            <Link className="btn plain" href={`/ask/${folder.id}`}>
              <Icon name="ask" size={18} /> 이 폴더에 묻기
            </Link>
            {folder.access === "own" && (
              <>
                <button type="button" className="btn plain" onClick={() => setOpen("people")}>
                  함께 쓰기{folder.members > 0 && ` (${folder.members}명)`}
                </button>
                <button type="button" className="btn plain" onClick={() => setOpen("change")}>
                  고치기
                </button>
              </>
            )}
          </div>
        )}
      </div>
      {!trash && (!!list?.length || query) && (
        <div className="sift">
          <label className="find">
            <Icon name="search" size={18} />
            <input
              type="search"
              aria-label="기록 찾기"
              placeholder="제목이나 오간 말로 찾기"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          {waiting > 0 && (
            <button type="button" className="chip" aria-pressed={only} onClick={() => setLeft(!only)}>
              확인할 것 <span className="num">{waiting}</span>
            </button>
          )}
        </div>
      )}
      {!list && <Blank />}
      {list?.length === 0 && (
        <div className="empty">
          {query ? (
            <p>찾는 말이 나오는 기록이 없습니다.</p>
          ) : trash ? (
            <p>휴지통이 비어 있습니다.</p>
          ) : folderId ? (
            <p>{folders && !folder ? "없는 폴더이거나 볼 권한이 없습니다." : "이 폴더는 비어 있습니다. 위에서 새로 기록하거나, 기록을 열고 더 보기에서 폴더에 넣으세요."}</p>
          ) : (
            <>
              <p>아직 기록이 없습니다.</p>
              <p className="quiet">위에서 어떤 대화인지 고르면 녹음하거나 파일을 올릴 수 있습니다.</p>
            </>
          )}
        </div>
      )}
      {[...days].map(([name, rows]) => (
        <section key={name} className="day">
          <h3>{name}</h3>
          {rows.map((r) => (
            <div key={r.id} className="entry-row">
              {trash ? (
                <div className="entry">
                  <Row entry={r} />
                </div>
              ) : (
                <Link href={r.hit ? `/record/${r.id}#u${r.hit.id}` : `/record/${r.id}`} className="entry">
                  <Row entry={r} />
                </Link>
              )}
              {trash ? (
                <div className="row">
                  <button type="button" className="btn plain small" onClick={() => restore(r)}>
                    되살리기
                  </button>
                  <button type="button" className="btn bare small danger" onClick={() => setDoomed(r)}>
                    완전히 지우기
                  </button>
                </div>
              ) : r.mine ? (
                <Menu label={<Icon name="more" size={18} />} name={`${r.title} 다루기`} className="btn bare small">
                  <button type="button" onClick={() => file(r.id)}>
                    폴더에 넣기
                  </button>
                  {["ready", "failed"].includes(r.status) && (
                    <button type="button" className="danger" onClick={() => discard(r)}>
                      휴지통에 넣기
                    </button>
                  )}
                </Menu>
              ) : (
                <span />
              )}
            </div>
          ))}
        </section>
      ))}
      {filing && (
        <FolderDialog
          record={filing}
          act={async (work) => {
            try {
              await work;
              const now = await api.get<RecordData>(`/records/${filing.id}`);
              setFiling((still) => (still?.id === now.id ? now : still)); // unless the window was closed meanwhile
              reload();
              again();
              return true;
            } catch (e) {
              fail(e);
              return false;
            }
          }}
          onClose={() => setFiling(null)}
        />
      )}
      {open === "change" && folder && <FolderForm folder={folder} onDone={reload} onClose={() => setOpen("")} />}
      {open === "people" && folder && (
        <FolderPeople
          folder={folder}
          onClose={() => {
            setOpen("");
            reload();
          }}
        />
      )}
      {doomed && (
        <Dialog title="완전히 지울까요?" danger submit="완전히 지우기" onSubmit={destroy} onClose={() => setDoomed(null)}>
          <p>
            ‘{doomed.title}’의 음성, 원문, 정리가 모두 사라집니다. 되돌릴 수 없습니다.
          </p>
        </Dialog>
      )}
    </main>
  );
}

function Blank() {
  return (
    <div className="blank" aria-hidden="true">
      {[70, 45, 60, 38, 52].map((w) => (
        <i key={w} style={{ width: `${w}%` }} />
      ))}
    </div>
  );
}

function Row({ entry: r }: { entry: Entry }) {
  return (
    <>
      <span className="num quiet">{time(r.recorded_at)}</span>
      <div className="what">
        <strong>{r.title}</strong>
        {r.hit ? (
          <p className="hit">
            <span className="num quiet">{clock(r.hit.start_ms)}</span> {r.hit.text}
          </p>
        ) : (
          r.gist && <p>{r.gist}</p>
        )}
      </div>
      {r.shape.some(Boolean) ? <MiniLanes shape={r.shape} /> : <span />}
      <div className="state">
        <span className="quiet">
          {r.form}, {length(r.duration_ms)}
          {!r.mine && `, ${r.owner_name}의 기록`}
        </span>
        <State entry={r} />
      </div>
    </>
  );
}

function State({ entry: r }: { entry: Entry }) {
  if (r.status === "recording")
    return (
      <strong style={{ color: "var(--seal)" }}>
        <i className="live-dot" /> 녹음 중
      </strong>
    );
  if (r.status === "paused") return <strong style={{ color: "var(--doubt)" }}>녹음 멈춤</strong>;
  if (r.status === "working") return <strong>처리 중</strong>;
  if (r.status === "failed") return <strong style={{ color: "var(--seal)" }}>처리 못 함</strong>;
  if (!r.items) return <span>정리 없음</span>;
  if (r.checked === r.items)
    return (
      <span className="done">
        <Icon name="check" size={16} /> 확인 끝남
      </span>
    );
  return (
    <span className="num left">
      <i style={{ "--part": r.checked / r.items } as React.CSSProperties} />
      {r.items}줄 중 {r.checked}줄 확인
    </span>
  );
}
