import { useEffect, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { heading, time } from "../format";
import { Bar } from "../parts/Bar";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { Menu } from "../parts/Menu";
import { useShelf } from "../parts/Shell";
import { fail, say } from "../parts/toast";
import { People } from "../record/dialogs";
import { Link } from "../router";
import type { Entry } from "../types";
import { FolderForm } from "./folders";

const unchecked = (r: Entry) => r.status === "ready" && r.checked < r.items;

export function HomePage({ trash, folderId }: { trash: boolean; folderId: string }) {
  const { folders, reload, lists } = useShelf();
  const { settings } = useHere();
  const [open, setOpen] = useState<"" | "change" | "people">("");
  const folder = folders?.find((f) => f.id === folderId);
  const [left, setLeft] = useState(false); // only what still needs a person
  const place = trash ? "trash" : folderId;
  const [list, setList] = useState<Entry[] | null>(lists.get(place) ?? null);
  const [turn, setTurn] = useState(0);
  const [doomed, setDoomed] = useState<Entry | null>(null);
  const busy = list?.some((r) => r.status === "working");
  const again = () => setTurn((n) => n + 1);

  useEffect(() => {
    setList(lists.get(place) ?? null);
    setLeft(false);
  }, [place, lists]);
  useEffect(() => {
    let live = true;
    const load = () =>
      api.get<Entry[]>(`/records?${new URLSearchParams({ ...(trash && { trash: "true" }), ...(folderId && { folder: folderId }) })}`).then((r) => {
        if (!live) return;
        setList(r);
        lists.set(place, r);
      }, fail);
    void load();
    const timer = busy ? setInterval(load, 4000) : 0;
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [trash, folderId, place, lists, busy, turn]);

  const days = new Map<string, Entry[]>();
  const waiting = trash ? 0 : (list ?? []).filter(unchecked).length;
  const only = left && waiting > 0; // the last one was checked: show everything again
  for (const r of (list ?? []).filter((r) => !only || unchecked(r))) {
    const key = heading(r.recorded_at);
    days.set(key, [...(days.get(key) ?? []), r]);
  }
  const restore = (r: Entry) =>
    api.post(`/records/${r.id}/restore`).then(() => {
      say("기록을 되살렸습니다");
      again();
    }, fail);
  const destroy = () =>
    api.delete(`/records/${doomed?.id}?forever=true`).then(() => {
      setDoomed(null);
      again();
    }, fail);
  const goes = (r: Entry) => Math.max(0, Math.ceil(settings.trash_days - (Date.now() / 1000 - (r.deleted_at ?? 0)) / 86_400));

  const lost = !!folderId && !!folders && !folder;
  const start = !trash && !lost && (
    <Link className="btn main-action" href={folder ? `/new?folder=${folder.id}` : "/new"}>
      새 기록
    </Link>
  );
  const empty = list?.length === 0;
  return (
    <main className="main">
      <Bar title={trash ? "휴지통" : folderId ? (folder?.name ?? "") : "모든 기록"}>
        {folder && (
          <Menu label={<Icon name="more" />} name="폴더 메뉴">
            <Link href={`/ask/${folder.id}`}>이 폴더에 묻기</Link>
            {folder.access === "own" && (
              <>
                <button type="button" onClick={() => setOpen("people")}>
                  함께 쓰기
                </button>
                <button type="button" onClick={() => setOpen("change")}>
                  폴더 고치기
                </button>
              </>
            )}
          </Menu>
        )}
        {!empty && start}
      </Bar>
      <div className="body">
        {empty || lost ? (
          <div className="empty">
            <p>{lost ? "없는 폴더이거나 볼 권한이 없습니다" : trash ? "비어 있음" : "기록 없음"}</p>
            {start}
          </div>
        ) : (
          <>
            {waiting > 0 && (
              <div className="tabs under" role="tablist">
                <button type="button" role="tab" aria-selected={!only} onClick={() => setLeft(false)}>
                  전체
                </button>
                <button type="button" role="tab" aria-selected={only} onClick={() => setLeft(true)}>
                  확인할 것 <span className="num">{waiting}</span>
                </button>
              </div>
            )}
            {!list && [38, 24, 31, 19, 27].map((w) => <div key={w} className="entry" aria-hidden="true"><i className="bone" style={{ width: `${w}rem` }} /></div>)}
            {[...days].map(([name, rows]) => (
              <section key={name}>
                <h2 className="day small dim">{name}</h2>
                {rows.map((r) =>
                  trash ? (
                    <Menu key={r.id} className="entry" name={r.title} label={<Row entry={r} at={`${goes(r)}일 뒤 삭제`} />}>
                      <button type="button" onClick={() => restore(r)}>
                        되살리기
                      </button>
                      <button type="button" className="danger" onClick={() => setDoomed(r)}>
                        완전히 지우기
                      </button>
                    </Menu>
                  ) : (
                    <Link key={r.id} href={`/record/${r.id}`} className="entry">
                      <Row entry={r} at={time(r.recorded_at)} />
                    </Link>
                  ),
                )}
              </section>
            ))}
          </>
        )}
      </div>
      {open === "change" && folder && <FolderForm folder={folder} onDone={reload} onClose={() => setOpen("")} />}
      {open === "people" && folder && (
        <Dialog
          title={`‘${folder.name}’ 함께 쓰기`}
          onClose={() => {
            setOpen("");
            reload();
          }}
        >
          <People path={`/folders/${folder.id}/members`} />
        </Dialog>
      )}
      {doomed && (
        <Dialog title="완전히 지울까요?" danger submit="완전히 지우기" onSubmit={destroy} onClose={() => setDoomed(null)}>
          <p>‘{doomed.title}’의 음성, 원문, 정리가 모두 사라집니다. 되돌릴 수 없습니다.</p>
        </Dialog>
      )}
    </main>
  );
}

function Row({ entry: r, at }: { entry: Entry; at: string }) {
  return (
    <>
      <span className="name">{r.title}</span>
      <span className="more dim">{r.gist}</span>
      <State entry={r} />
      <span className="wide small dim">{r.mine ? r.form : r.owner_name}</span>
      <span className="num small dim">{at}</span>
    </>
  );
}

/** What is finished says nothing. */
function State({ entry: r }: { entry: Entry }) {
  if (r.status === "recording") return <span className="state busy small">녹음 중</span>;
  if (r.status === "paused") return <span className="state look small">녹음 멈춤</span>;
  if (r.status === "working") return <span className="state busy small">정리 중</span>;
  if (r.status === "failed") return <span className="state fail small">받아쓰기 실패</span>;
  if (!unchecked(r)) return <span />;
  return (
    <span className="num small dim" aria-label={`${r.items}줄 중 ${r.checked}줄 확인`}>
      {r.checked}/{r.items}
    </span>
  );
}
