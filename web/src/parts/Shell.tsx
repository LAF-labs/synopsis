import { type ReactNode, createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { ChangePassword } from "../pages/SignIn";
import { FolderForm } from "../pages/folders";
import { Link, go } from "../router";
import type { Entry, Folder, Form } from "../types";
import { Dialog } from "./Dialog";
import { Finder } from "./Finder";
import { Icon } from "./Icon";
import { Look } from "./Look";
import { Menu } from "./Menu";
import { Shortcuts } from "./Shortcuts";
import { letter } from "./letter";
import { fail, say } from "./toast";
import { useWide } from "./useWide";

type Window = "" | "find" | "keys" | "look" | "password" | "folder" | "start" | "more";

interface Shelf {
  folders: Folder[] | null;
  forms: Form[];
  reload: () => void;
  open: (window: Window) => void;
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
  const [alone, setAlone] = useState(false);
  const lists = useRef(new Map<string, Entry[]>());
  const [slim, setSlim] = useState(() => localStorage.getItem("synopsis.rail") ?? "");
  const roomy = useWide(1280);
  const narrow = slim ? slim === "slim" : !roomy;

  const reload = useCallback(() => {
    api.get<Folder[]>("/folders").then(setFolders, fail);
    api.get<Form[]>("/templates").then(setForms, fail);
  }, []);
  useEffect(reload, [reload, at]);

  useEffect(() => {
    if (alone) return;
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && letter(e) === "k") {
        // Over another window it would hide what is being written there.
        if (document.querySelector("dialog[open], [aria-modal]")) return;
        e.preventDefault();
        setOpen("find");
      } else if (e.key === "?" && !typing(e) && !document.querySelector("dialog[open], [aria-modal]")) {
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
  const shelf = useMemo(() => ({ folders, forms, reload, open: setOpen, setAlone, lists: lists.current }), [folders, forms, reload]);
  const close = () => setOpen("");
  const home = ["", "record", "new"].includes(at);
  const link = (href: string, name: string, icon: Parameters<typeof Icon>[0]["name"], on: boolean) => (
    <Link href={href} aria-current={on ? "page" : undefined} title={narrow ? name : undefined}>
      <Icon name={icon} />
      <span>{name}</span>
    </Link>
  );
  const others = (
    <>
      {link("/forms", "양식", "form", at === "forms")}
      {link("/words", "낱말", "word", at === "words")}
      {user.role === "admin" && link("/admin", "관리", "tune", at === "admin")}
      {link("/trash", "휴지통", "trash", at === "trash")}
    </>
  );
  const own = (
    <>
      <button type="button" onClick={() => setOpen("look")}>
        글자 크기와 화면색
      </button>
      <button type="button" className="only-keys" onClick={() => setOpen("keys")}>
        자판으로 쓰기
      </button>
      {!user.company && (
        <button type="button" onClick={() => setOpen("password")}>
          비밀번호 바꾸기
        </button>
      )}
      <hr />
      <button type="button" onClick={leave}>
        로그아웃
      </button>
    </>
  );
  const starts = forms.map((f) => (
    <Link key={f.id} href={`/new/${f.id}${at === "folder" ? `?folder=${within}` : ""}`}>
      <strong>{f.name}</strong>
      <small>{f.about}</small>
    </Link>
  ));
  return (
    <Around.Provider value={shelf}>
      <div className="shell" data-slim={narrow || undefined} data-at={at || "home"} data-alone={alone || undefined}>
        {!alone && (<header className="rail">
          <div className="crown">
            <Link href="/" className="logo" aria-label="Synopsis 첫 화면">
              <img src="/icon.svg" alt="" />
              <span>Synopsis</span>
            </Link>
            <button
              type="button"
              className="fold"
              aria-label={narrow ? "메뉴 펴기" : "메뉴 접기"}
              title={narrow ? "메뉴 펴기" : "메뉴 접기"}
              onClick={() => {
                const to = narrow ? "wide" : "slim";
                localStorage.setItem("synopsis.rail", to);
                setSlim(to);
              }}
            >
              <Icon name="rail" />
            </button>
          </div>
          <Menu
            left
            className="btn start"
            name="새 기록"
            label={
              <>
                <Icon name="mic" />
                <span>새 기록</span>
              </>
            }
          >
            <div className="starting">{starts}</div>
          </Menu>
          <button type="button" className="seek" aria-label="찾기" onClick={() => setOpen("find")}>
            <Icon name="search" />
            <span>찾기</span>
            <kbd>{/Mac|iP/.test(navigator.platform) ? "⌘K" : "Ctrl K"}</kbd>
          </button>
          <nav aria-label="주 메뉴">
            {link("/", "모든 기록", "list", home)}
            {link("/ask", "기록에 묻기", "ask", at === "ask")}
          </nav>
          <nav aria-label="폴더" className="drawers">
            <div className="over">
              <h2>폴더</h2>
              <button type="button" aria-label="새 폴더" title="새 폴더" onClick={() => setOpen("folder")}>
                <Icon name="plus" size={18} />
              </button>
            </div>
            {folders?.map((f) => (
              <Link key={f.id} href={`/folder/${f.id}`} title={f.name} aria-current={at === "folder" && within === f.id ? "page" : undefined}>
                <Icon name="folder" />
                <span>{f.name}</span>
                <small className="num">{f.records}</small>
              </Link>
            ))}
            {folders?.length === 0 && <p className="quiet small">사건, 환자, 일감별로 기록을 모아 둘 수 있습니다.</p>}
          </nav>
          <nav aria-label="그 밖의 메뉴">{others}</nav>
          <Menu
            left
            up
            className="me"
            name={`${user.name} 메뉴`}
            label={
              <>
                <Icon name="person" />
                <span>{user.name}</span>
              </>
            }
          >
            {own}
          </Menu>
        </header>)}
        <div className="page">{children}</div>
        {!alone && (<nav className="thumb" aria-label="아래 메뉴">
          {link("/", "기록", "list", home || at === "folder")}
          <button type="button" onClick={() => setOpen("find")}>
            <Icon name="search" />
            <span>찾기</span>
          </button>
          <button type="button" className="go" onClick={() => setOpen("start")}>
            <i>
              <Icon name="mic" size={24} />
            </i>
            <span>새 기록</span>
          </button>
          {link("/ask", "묻기", "ask", at === "ask")}
          <button
            type="button"
            aria-current={["forms", "words", "admin", "trash"].includes(at) ? "page" : undefined}
            onClick={() => setOpen("more")}
          >
            <Icon name="more" />
            <span>메뉴</span>
          </button>
        </nav>)}
      </div>
      {open === "find" && <Finder onClose={close} />}
      {open === "keys" && <Shortcuts onClose={close} />}
      {open === "look" && <Look onClose={close} />}
      {open === "password" && <ChangePassword onDone={close} />}
      {open === "folder" && <FolderForm onDone={reload} onClose={close} />}
      {open === "start" && (
        <Dialog title="어떤 대화인가요?" low onClose={close}>
          <div className="starting" onClick={close}>
            {starts}
          </div>
        </Dialog>
      )}
      {open === "more" && (
        <Dialog title={user.name} low onClose={close}>
          <nav className="more" aria-label="그 밖의 메뉴" onClick={(e) => (e.target as HTMLElement).closest("a") && close()}>
            {others}
          </nav>
          <div className="more">{own}</div>
        </Dialog>
      )}
    </Around.Provider>
  );
}
