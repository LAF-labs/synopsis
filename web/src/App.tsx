import { type ReactNode, createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "./api";
import { AdminPage } from "./pages/Admin";
import { AskPage } from "./pages/Ask";
import { DesignPage } from "./pages/Design";
import { FormsPage } from "./pages/Forms";
import { HomePage } from "./pages/Home";
import { PreparePage } from "./pages/Prepare";
import { RecordPage } from "./pages/Record";
import { ChangePassword, SetupPage, SignInPage } from "./pages/SignIn";
import { WordsPage } from "./pages/Words";
import { Dialog } from "./parts/Dialog";
import { Menu } from "./parts/Menu";
import { Toasts, fail, say } from "./parts/toast";
import { Link, go, usePath } from "./router";
import type { Settings, Start, User } from "./types";

const Here = createContext<{ user: User; settings: Settings; refresh: () => Promise<void> } | null>(null);
export function useHere() {
  const here = useContext(Here);
  if (!here) throw new Error("Used outside the signed-in pages");
  return here;
}

export function App() {
  const path = usePath();
  const [start, setStart] = useState<Start | null>(null);
  const [problem, setProblem] = useState("");
  const refresh = useCallback(() => {
    return api.get<Start>("/start").then(
      (s) => {
        setProblem("");
        setStart(s);
      },
      (e) => setProblem(e.message),
    );
  }, []);
  useEffect(() => {
    refresh();
    window.addEventListener("synopsis:signed-out", refresh);
    return () => window.removeEventListener("synopsis:signed-out", refresh);
  }, [refresh]);

  useEffect(() => {
    if (!start?.user || !new URLSearchParams(location.search).has("entered")) return;
    const back = sessionStorage.getItem("synopsis.back") ?? "/";
    sessionStorage.removeItem("synopsis.back");
    go(back, true);
  }, [start]);

  let page: ReactNode = null;
  if (path === "/design") page = <DesignPage />;
  else if (problem && !start)
    page = (
      <main className="center stack">
        <p>{problem}</p>
        <button type="button" className="btn" onClick={refresh}>
          다시 연결
        </button>
      </main>
    );
  else if (start?.setup) page = <SetupPage onDone={refresh} />;
  else if (start && !start.user) page = <SignInPage place={start.place} company={start.company} onDone={refresh} />;
  else if (start?.user?.must_change) page = <ChangePassword forced onDone={refresh} />;
  else if (start?.user && start.settings)
    page = (
      <Here.Provider value={{ user: start.user, settings: start.settings, refresh }}>
        <Pages path={path} />
      </Here.Provider>
    );
  return (
    <>
      {page}
      <Toasts />
    </>
  );
}

function Pages({ path }: { path: string }) {
  const { user } = useHere();
  const [, first = "", second = ""] = path.split("/");
  // Recording takes the whole screen: nothing on it leads away by accident.
  if (first === "record" && second) return <RecordPage key={second} id={second} />;
  const page =
    first === "new" ? (
      <PreparePage key={second} templateId={second} />
    ) : first === "forms" ? (
      <FormsPage />
    ) : first === "words" ? (
      <WordsPage />
    ) : first === "admin" && user.role === "admin" ? (
      <AdminPage tab={second} />
    ) : first === "ask" ? (
      <AskPage folderId={second} />
    ) : (
      <HomePage trash={first === "trash"} folderId={first === "folder" ? second : ""} />
    );
  return (
    <>
      <Top at={first} />
      {page}
    </>
  );
}

export function Top({ at }: { at: string }) {
  const { user, refresh } = useHere();
  const [open, setOpen] = useState<"" | "look" | "password">("");
  const leave = () =>
    api.post<{ next: string | null; still_in: boolean }>(`/logout${user.company ? "?company=1" : ""}`).then(async ({ next, still_in }) => {
      go("/");
      await refresh(); // nothing of this person is left for the back button
      if (next) location.replace(next); // out of the company's sign-in server too
      if (still_in) say("회사 로그인 서버에서는 로그아웃하지 못했습니다. 함께 쓰는 PC이면 브라우저를 모두 닫아 주세요");
    }, fail);
  const link = (href: string, name: string, on: boolean) => (
    <Link href={href} aria-current={on ? "page" : undefined}>
      {name}
    </Link>
  );
  return (
    <header className="top">
      <Link href="/" className="logo">
        <img src="/icon.svg" alt="" />
        Synopsis
      </Link>
      <nav aria-label="주 메뉴">
        {link("/", "기록", ["", "record", "new", "trash", "folder"].includes(at))}
        {link("/ask", "묻기", at === "ask")}
        {link("/forms", "양식", at === "forms")}
        {link("/words", "낱말", at === "words")}
        {user.role === "admin" && link("/admin", "관리", at === "admin")}
      </nav>
      <div className="end">
        <Menu label={user.name} name={`${user.name} 메뉴`} className="btn bare">
          <button type="button" onClick={() => setOpen("look")}>
            글자 크기와 화면색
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
        </Menu>
      </div>
      {open === "look" && <Look onClose={() => setOpen("")} />}
      {open === "password" && <ChangePassword onDone={() => setOpen("")} />}
    </header>
  );
}

function Look({ onClose }: { onClose: () => void }) {
  const [look, setLook] = useState<{ size?: string; theme?: string }>(() =>
    JSON.parse(localStorage.getItem("synopsis.look") ?? "{}"),
  );
  const change = (part: typeof look) => {
    const now = { ...look, ...part };
    localStorage.setItem("synopsis.look", JSON.stringify(now));
    window.dispatchEvent(new Event("synopsis:look"));
    setLook(now);
  };
  const choice = (key: "size" | "theme", value: string, name: string) => (
    <label className="choice" key={value}>
      <input type="radio" name={key} checked={(look[key] ?? "") === value} onChange={() => change({ [key]: value })} />
      <span>{name}</span>
    </label>
  );
  return (
    <Dialog title="글자 크기와 화면색" onClose={onClose}>
      <fieldset className="field">
        <legend>글자 크기</legend>
        <div className="choices">
          {choice("size", "", "보통")}
          {choice("size", "large", "크게")}
          {choice("size", "largest", "아주 크게")}
        </div>
      </fieldset>
      <fieldset className="field">
        <legend>화면색</legend>
        <div className="choices">
          {choice("theme", "", "기기 설정대로")}
          {choice("theme", "light", "밝게")}
          {choice("theme", "dark", "어둡게")}
        </div>
      </fieldset>
      <p className="quiet small">이 브라우저에만 적용됩니다.</p>
    </Dialog>
  );
}
