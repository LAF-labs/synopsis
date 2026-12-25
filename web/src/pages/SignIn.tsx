import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { api } from "../api";
import { Dialog } from "../parts/Dialog";
import { say } from "../parts/toast";
import { go } from "../router";
import type { Start } from "../types";

function Door({ title, onSubmit, children }: { title: string; onSubmit: (e: FormEvent) => void; children: ReactNode }) {
  return (
    <main className="door">
      <form className="form" onSubmit={onSubmit}>
        <h1>{title}</h1>
        {children}
      </form>
    </main>
  );
}

function useSend(send: () => Promise<unknown>, done: () => void) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    setError("");
    send()
      .then(done, (x) => setError(x.message))
      .finally(() => setBusy(false));
  };
  return { error, busy, submit };
}

function Input({ label, ...rest }: { label: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  const id = `f-${rest.name}`;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" {...rest} />
    </div>
  );
}

const Problem = ({ text }: { text: string }) => (
  <p className="error" role="alert" hidden={!text}>
    {text}
  </p>
);

const REFUSED: Record<string, string> = {
  away: "회사 로그인 서버에 연결할 수 없습니다. 잠시 뒤에 다시 해 보고, 계속되면 관리자에게 알려 주세요.",
  again: "로그인을 마치지 못했습니다. 다시 눌러 주세요.",
  no: "회사 로그인 서버가 Synopsis 사용을 허락하지 않았습니다. 회사 전산 담당자에게 물어보세요.",
  closed: "이 계정은 Synopsis에서 막혀 있습니다. 관리자에게 물어보세요.",
  taken: "같은 아이디를 쓰는 Synopsis 계정이 있습니다. 관리자에게 알려 주세요.",
};

/** To the company's sign-in server. It brings people back to the first page, and `App` from there to where they were. */
function leave(afresh: boolean) {
  sessionStorage.setItem("synopsis.back", location.pathname + location.search + location.hash);
  location.assign(`/api/company${afresh ? "?afresh=1" : ""}`);
}

export function SignInPage({ place, company, onDone }: { place: string; company: Start["company"]; onDone: () => void }) {
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const { error, busy, submit } = useSend(() => api.post("/login", { login: login.trim(), password }), onDone);
  const [refused] = useState(() => new URLSearchParams(location.search).get("refused") ?? "");
  useEffect(() => {
    if (refused) go(location.pathname, true); // said once, not again after a reload
  }, [refused]);
  const own = (
    <>
      <Input label="아이디" name="login" autoComplete="username" autoCapitalize="none" autoFocus required value={login} onChange={(e) => setLogin(e.target.value)} />
      <Input label="비밀번호" name="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
      <Problem text={error} />
    </>
  );
  const title = place || "Synopsis";
  if (company === "sso")
    return (
      <Door title={title} onSubmit={submit}>
        <Problem text={REFUSED[refused] ?? ""} />
        <button type="button" className="btn main-action" onClick={() => leave(["no", "closed", "taken"].includes(refused))}>
          회사 계정으로 로그인
        </button>
        <details>
          <summary>Synopsis 아이디로 로그인</summary>
          <div className="form">
            {own}
            <button className="btn" disabled={busy}>
              로그인
            </button>
          </div>
        </details>
      </Door>
    );
  return (
    <Door title={title} onSubmit={submit}>
      {own}
      <button className="btn main-action" disabled={busy}>
        로그인
      </button>
    </Door>
  );
}

export function SetupPage({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ place: "", name: "", login: "", password: "" });
  const { error, busy, submit } = useSend(() => api.post("/setup", form), onDone);
  const field = (name: keyof typeof form) => ({
    name,
    value: form[name],
    onChange: (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [name]: e.target.value }),
  });
  return (
    <Door title="관리자 계정" onSubmit={submit}>
        <Input label="기관 이름" placeholder="비워 둬도 됨" maxLength={60} {...field("place")} />
        <Input label="이름" autoComplete="name" required maxLength={60} {...field("name")} />
        <Input label="아이디" placeholder="영문, 숫자, 점, 밑줄" autoComplete="username" autoCapitalize="none" required pattern="[A-Za-z0-9._\-]{2,40}" {...field("login")} />
        <Input label="비밀번호" placeholder="10자 이상" type="password" autoComplete="new-password" required minLength={10} {...field("password")} />
        <Problem text={error} />
        <button className="btn main-action" disabled={busy}>
          관리자 계정 만들기
        </button>
    </Door>
  );
}

export function ChangePassword({ forced, onDone }: { forced?: boolean; onDone: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const { error, busy, submit } = useSend(
    () => api.post("/password", { current, new: next }),
    () => {
      say("비밀번호를 바꿨습니다");
      onDone();
    },
  );
  const fields = (
    <>
      <Input label="지금 비밀번호" name="current" type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
      <Input label="새 비밀번호" placeholder="10자 이상" name="next" type="password" autoComplete="new-password" required minLength={10} value={next} onChange={(e) => setNext(e.target.value)} />
      <Problem text={error} />
    </>
  );
  if (!forced)
    return (
      <Dialog title="비밀번호 바꾸기" submit="비밀번호 바꾸기" busy={busy} onSubmit={() => submit()} onClose={onDone}>
        {fields}
      </Dialog>
    );
  return (
    <Door title="새 비밀번호 정하기" onSubmit={submit}>
        {fields}
        <button className="btn main-action" disabled={busy}>
          비밀번호 바꾸기
        </button>
    </Door>
  );
}
