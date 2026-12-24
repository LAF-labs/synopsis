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
import { Shell } from "./parts/Shell";
import { Toasts } from "./parts/toast";
import { go, usePath } from "./router";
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
  return (
    <Shell at={first} within={second}>
      {first === "record" && second ? (
        <RecordPage key={second} id={second} />
      ) : first === "new" ? (
        <PreparePage key={second} templateId={second} />
      ) : first === "forms" ? (
        <FormsPage />
      ) : first === "words" ? (
        <WordsPage />
      ) : first === "admin" && user.role === "admin" ? (
        <AdminPage tab={second} />
      ) : first === "ask" ? (
        <AskPage key={second} folderId={second} />
      ) : (
        <HomePage trash={first === "trash"} folderId={first === "folder" ? second : ""} />
      )}
    </Shell>
  );
}
