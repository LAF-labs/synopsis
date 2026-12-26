import { Fragment, type ReactNode, createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { ChangePassword } from "../pages/SignIn";
import { FolderForm } from "../pages/folders";
import { Link, go } from "../router";
import type { Entry, Folder, Form } from "../types";
import { Finder } from "./Finder";
import { Icon, type IconName } from "./Icon";
import { Look } from "./Look";
import { Menu } from "./Menu";
import { Shortcuts } from "./Shortcuts";
import { letter } from "./letter";
import { fail, say } from "./toast";

type Window = "" | "find" | "keys" | "look" | "password" | "folder";

interface Shelf {
  folders: Folder[] | null;
  forms: Form[];
  reload: () => void;
  setSide: (open: boolean) => void;
  setAlone: (alone: boolean) => void;
  lists: Map<string, Entry[]>; // what was last shown, so that going back does not start from an empty page
}
const Around = createContext<Shelf | null>(null);
/** What every page may need: the folders, the forms, and the windows that open from anywhere. */
export function useShelf(): Shelf {
  const shelf = useContext(Around);
  if (!shelf) throw new Error("Used outside the shell");
  return shelf;
}

/** While people are being recorded, nothing on the screen leads away by accident. */
export function useAlone(): void {
  const { setAlone } = useShelf();
  useLayoutEffect(() => {
    setAlone(true);
    return () => setAlone(false);
  }, [setAlone]);
}

const typing = (e: KeyboardEvent) => !!(e.target as HTMLElement).closest("input, textarea, select, dialog, [contenteditable]");

export function Shell({ at, within, children }: { at: string; within: string; children: ReactNode }) {
  const { user, refresh } = useHere();
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [forms, setForms] = useState<Form[]>([]);
  const [open, setOpen] = useState<Window>("");
  const [side, setSide] = useState(false); // the drawer of a phone
  const [alone, setAlone] = useState(false);
  const lists = useRef(new Map<string, Entry[]>());

  const reload = useCallback(() => {
    api.get<Folder[]>("/folders").then(setFolders, fail);
    api.get<Form[]>("/templates").then(setForms, fail);
  }, []);
  useEffect(reload, [reload, at]);
  useEffect(() => setSide(false), [at, within]);

  useEffect(() => {
    if (alone) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSide(false);
      if (document.querySelector("dialog[open], [aria-modal]")) return; // it would hide what is being written there
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && letter(e) === "k") {
        e.preventDefault();
        setOpen("find");
      } else if (e.key === "?" && !typing(e)) {
        e.preventDefault();
        setOpen("keys");
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [alone]);

  const leave = () =>
    api.post<{ next: string | null; still_in: boolean }>(`/logout${user.company ? "?company=1" : ""}`).then(async ({ next, still_in }) => {
      go("/");
      await refresh(); // nothing of this person is left for the back button
      if (next) location.replace(next); // out of the company's sign-in server too
      if (still_in) say("회사 로그인 서버에서는 로그아웃하지 못했습니다. 함께 쓰는 PC이면 브라우저를 모두 닫아 주세요");
    }, fail);
  const shelf = useMemo(() => ({ folders, forms, reload, setSide, setAlone, lists: lists.current }), [folders, forms, reload]);
  const close = () => setOpen("");
  const link = (href: string, name: string, icon: IconName, on: boolean) => (
    <Link href={href} aria-current={on ? "page" : undefined}>
      <Icon name={icon} />
      <span>{name}</span>
    </Link>
  );
  return (
    <Around.Provider value={shelf}>
      <div className="app" data-side={side ? "open" : undefined} data-alone={alone || undefined} onClick={(e) => e.target === e.currentTarget && setSide(false)}>
        {!alone && (
          <header className="side" onClick={(e) => (e.target as HTMLElement).closest("a, .find") && setSide(false)}>
            <Link href="/" className="side-name">
              Synopsis
            </Link>
            <nav className="nav" aria-label="주 메뉴">
              <button type="button" className="find" onClick={() => setOpen("find")}>
                <Icon name="search" />
                <span>찾기</span>
              </button>
              {link("/", "모든 기록", "list", ["", "record", "new"].includes(at))}
              {link("/ask", "기록에 묻기", "ask", at === "ask")}
              {link("/forms", "양식", "form", at === "forms")}
              {link("/words", "낱말", "word", at === "words")}
            </nav>
            <nav className="nav" aria-label="폴더">
              <div className="over">
                <h2 className="small dim">폴더</h2>
                <button type="button" aria-label="새 폴더" onClick={() => setOpen("folder")}>
                  <Icon name="plus" />
                </button>
              </div>
              {folders?.map((f) => (
                <Fragment key={f.id}>{link(`/folder/${f.id}`, f.name, "folder", at === "folder" && within === f.id)}</Fragment>
              ))}
            </nav>
            <div className="nav side-end">
              <Menu
                className=""
                name={`${user.name} 메뉴`}
                label={
                  <>
                    <Icon name="person" />
                    <span>{user.name}</span>
                  </>
                }
              >
                {user.role === "admin" && <Link href="/admin">관리</Link>}
                <Link href="/trash">휴지통</Link>
                <button type="button" onClick={() => setOpen("look")}>
                  화면 설정
                </button>
                <button type="button" className="only-keys" onClick={() => setOpen("keys")}>
                  단축키
                </button>
                {!user.company && (
                  <button type="button" onClick={() => setOpen("password")}>
                    비밀번호 바꾸기
                  </button>
                )}
                <button type="button" onClick={leave}>
                  로그아웃
                </button>
              </Menu>
            </div>
          </header>
        )}
        {children}
      </div>
      {open === "find" && <Finder onClose={close} />}
      {open === "keys" && <Shortcuts onClose={close} />}
      {open === "look" && <Look onClose={close} />}
      {open === "password" && <ChangePassword onDone={close} />}
      {open === "folder" && <FolderForm onDone={reload} onClose={close} />}
    </Around.Provider>
  );
}
