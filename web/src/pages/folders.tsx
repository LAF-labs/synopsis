import { useState } from "react";
import { api } from "../api";
import { Dialog } from "../parts/Dialog";
import { fail, say } from "../parts/toast";
import { People } from "../record/dialogs";
import { go } from "../router";
import type { Folder } from "../types";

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
      say("폴더를 없앴습니다");
      go("/");
      onDone();
      onClose(); // the page stays, and would open this again for the next folder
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
        <label htmlFor="folder-about">정리할 때 참고할 내용</label>
        <textarea id="folder-about" className="input" maxLength={1000} value={about} onChange={(e) => setAbout(e.target.value)} />
      </div>
      {folder && (
        <button type="button" className="btn danger start" onClick={() => setDoomed(true)}>
          폴더 없애기
        </button>
      )}
    </Dialog>
  );
}

export function FolderPeople({ folder, onClose }: { folder: Folder; onClose: () => void }) {
  return (
    <Dialog title={`‘${folder.name}’ 함께 쓰기`} onClose={onClose}>
      <People path={`/folders/${folder.id}/members`} />
    </Dialog>
  );
}
