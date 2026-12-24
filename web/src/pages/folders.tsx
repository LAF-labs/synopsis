import { useState } from "react";
import { api } from "../api";
import { Dialog } from "../parts/Dialog";
import { fail, say } from "../parts/toast";
import { People } from "../record/dialogs";
import { Link, go } from "../router";
import type { Folder } from "../types";

/** The folders as a row of tabs above the records. */
export function FolderBar({ folders, at, onNew }: { folders: Folder[]; at: string; onNew: () => void }) {
  return (
    <nav className="folders" aria-label="폴더">
      <Link href="/" aria-current={at ? undefined : "page"}>
        모든 기록
      </Link>
      {folders.map((f) => (
        <Link key={f.id} href={`/folder/${f.id}`} aria-current={f.id === at ? "page" : undefined}>
          {f.name} <span className="num quiet">{f.records}</span>
        </Link>
      ))}
      <button type="button" onClick={onNew}>
        새 폴더
      </button>
    </nav>
  );
}

export function FolderForm({ folder, onDone, onClose }: { folder?: Folder; onDone: () => void; onClose: () => void }) {
  const [name, setName] = useState(folder?.name ?? "");
  const [about, setAbout] = useState(folder?.about ?? "");
  const [doomed, setDoomed] = useState(false);
  const save = async () => {
    try {
      if (folder) await api.put(`/folders/${folder.id}`, { name, about });
      else go(`/folder/${(await api.post<{ id: string }>("/folders", { name, about })).id}`);
      onDone();
      onClose();
    } catch (e) {
      fail(e);
    }
  };
  const remove = () =>
    api.delete(`/folders/${folder?.id}`).then(() => {
      say("폴더를 없앴습니다. 기록은 그대로 있습니다.");
      go("/");
      onDone();
    }, fail);
  if (doomed)
    return (
      <Dialog title="폴더를 없앨까요?" danger submit="폴더 없애기" onSubmit={remove} onClose={() => setDoomed(false)}>
        <p>안에 든 기록은 지워지지 않습니다. 이 폴더로만 기록을 보던 사람은 더 볼 수 없습니다.</p>
      </Dialog>
    );
  return (
    <Dialog title={folder ? "폴더 고치기" : "새 폴더"} submit={folder ? "저장" : "만들기"} busy={!name.trim()} onSubmit={save} onClose={onClose}>
      <div className="field">
        <label htmlFor="folder-name">이름</label>
        <input id="folder-name" className="input" autoFocus maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="folder-about">무엇에 대한 폴더인가요?</label>
        <textarea id="folder-about" className="input" maxLength={1000} value={about} onChange={(e) => setAbout(e.target.value)} />
        <p className="hint">사건 개요, 자주 나오는 사람과 회사처럼 정리할 때 알아야 할 것을 적어 두면 이 폴더의 기록을 정리할 때마다 참고합니다.</p>
      </div>
      {folder && (
        <div>
          <button type="button" className="btn bare small danger" onClick={() => setDoomed(true)}>
            폴더 없애기
          </button>
        </div>
      )}
    </Dialog>
  );
}

export function FolderPeople({ folder, onClose }: { folder: Folder; onClose: () => void }) {
  return (
    <Dialog title={`‘${folder.name}’ 함께 쓰기`} onClose={onClose}>
      <p className="quiet">고른 사람은 지금 있는 기록과 앞으로 넣을 기록을 모두 봅니다. ‘고치기까지’인 사람은 자기 기록도 넣을 수 있습니다.</p>
      <People path={`/folders/${folder.id}/members`} />
    </Dialog>
  );
}
