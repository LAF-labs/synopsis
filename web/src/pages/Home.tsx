import { useCallback, useEffect, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { clock, day, length, time } from "../format";
import { Dialog } from "../parts/Dialog";
import { MiniLanes } from "../parts/Lanes";
import { fail, say } from "../parts/toast";
import { Link } from "../router";
import type { Entry, Folder, Form } from "../types";
import { FolderBar, FolderForm, FolderPeople } from "./folders";

export function useForms(): Form[] {
  const [forms, set] = useState<Form[]>([]);
  useEffect(() => {
    api.get<Form[]>("/templates").then(set, fail);
  }, []);
  return forms;
}

export function HomePage({ trash, folderId }: { trash: boolean; folderId: string }) {
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [open, setOpen] = useState<"" | "new" | "change" | "people">("");
  const loadFolders = useCallback(() => api.get<Folder[]>("/folders").then(setFolders, fail), []);
  useEffect(() => void loadFolders(), [loadFolders]);
  const folder = folders?.find((f) => f.id === folderId);
  const { settings } = useHere();
  const forms = useForms();
  const [query, setQuery] = useState("");
  const [list, setList] = useState<Entry[] | null>(null);
  const [turn, setTurn] = useState(0);
  const [doomed, setDoomed] = useState<Entry | null>(null);
  const busy = list?.some((r) => r.status === "working");

  useEffect(() => {
    let live = true;
    const load = () =>
      api.get<Entry[]>(`/records?q=${encodeURIComponent(query)}${trash ? "&trash=true" : ""}${folderId ? `&folder=${folderId}` : ""}`).then((r) => live && setList(r), fail);
    const wait = setTimeout(load, query ? 250 : 0);
    const again = busy ? setInterval(load, 4000) : 0;
    return () => {
      live = false;
      clearTimeout(wait);
      clearInterval(again);
    };
  }, [query, trash, folderId, busy, turn]);

  const days = new Map<string, Entry[]>();
  for (const r of list ?? []) {
    const key = day(r.recorded_at);
    days.set(key, [...(days.get(key) ?? []), r]);
  }
  const restore = (r: Entry) =>
    api.post(`/records/${r.id}/restore`).then(() => {
      say("기록을 되살렸습니다");
      setTurn((n) => n + 1);
    }, fail);
  const destroy = () =>
    api.delete(`/records/${doomed?.id}?forever=true`).then(() => {
      say("완전히 지웠습니다");
      setDoomed(null);
      setTurn((n) => n + 1);
    }, fail);

  return (
    <main className="wrap">
      {!trash && (
        <section aria-labelledby="starts">
          <h1 id="starts" className="sr">
            새 기록
          </h1>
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
      {!trash && folders && <FolderBar folders={folders} at={folderId} onNew={() => setOpen("new")} />}
      <div className="head" style={{ marginBottom: 0, alignItems: "center" }}>
        <div>
          <h2>{trash ? "휴지통" : folder ? folder.name : "지난 기록"}</h2>
          {folder?.about && <p className="quiet">{folder.about}</p>}
          {folder && folder.access !== "own" && <p className="quiet small">{folder.owner_name}님의 폴더</p>}
          {trash && <p className="quiet">지운 지 {settings.trash_days}일이 지나면 완전히 사라집니다.</p>}
        </div>
        <div className="row" style={{ flex: "1 1 32rem", justifyContent: "flex-end" }}>
          {!trash && (
            <input
              className="input find"
              type="search"
              aria-label="기록 찾기"
              placeholder="제목, 정리, 오간 말에서 찾기"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          )}
          {folder ? (
            <>
              <Link className="btn plain" href={`/ask/${folder.id}`}>
                이 폴더에 묻기
              </Link>
              {folder.access === "own" && (
                <>
                  <button type="button" className="btn bare" onClick={() => setOpen("people")}>
                    함께 쓰기{folder.members > 0 && ` (${folder.members}명)`}
                  </button>
                  <button type="button" className="btn bare" onClick={() => setOpen("change")}>
                    고치기
                  </button>
                </>
              )}
            </>
          ) : (
            <Link className="btn bare" href={trash ? "/" : "/trash"}>
              {trash ? "기록으로 돌아가기" : "휴지통"}
            </Link>
          )}
        </div>
      </div>
      {list?.length === 0 && (
        <div className="empty" style={{ marginTop: "2.4rem" }}>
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
          {rows.map((r) =>
            trash ? (
              <div key={r.id} className="entry">
                <Row entry={r} />
                <div className="row" style={{ gridColumn: "1 / -1", justifyContent: "flex-end" }}>
                  <button type="button" className="btn plain small" onClick={() => restore(r)}>
                    되살리기
                  </button>
                  <button type="button" className="btn bare small" onClick={() => setDoomed(r)}>
                    완전히 지우기
                  </button>
                </div>
              </div>
            ) : (
              <Link key={r.id} href={r.hit ? `/record/${r.id}#u${r.hit.id}` : `/record/${r.id}`} className="entry">
                <Row entry={r} />
              </Link>
            ),
          )}
        </section>
      ))}
      {open === "new" && <FolderForm onDone={loadFolders} onClose={() => setOpen("")} />}
      {open === "change" && folder && <FolderForm folder={folder} onDone={loadFolders} onClose={() => setOpen("")} />}
      {open === "people" && folder && (
        <FolderPeople
          folder={folder}
          onClose={() => {
            setOpen("");
            void loadFolders();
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
        <State entry={r} />
        <div>
          {r.form}, {length(r.duration_ms)}
        </div>
        {!r.mine && <div>{r.owner_name}의 기록</div>}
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
  if (!r.items) return <strong>정리 없음</strong>;
  return r.checked === r.items ? <strong>확인 끝남</strong> : <span className="num">확인 {r.checked}/{r.items}</span>;
}
