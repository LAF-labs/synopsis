import { type FormEvent, type ReactNode, useState } from "react";
import { api } from "../api";
import { Dialog } from "../parts/Dialog";
import { say } from "../parts/toast";

/** The left half shows the product at work: what was said, and the one line that came out of it. */
function Door({ children }: { children: ReactNode }) {
  return (
    <main className="door">
      <div className="said" aria-hidden="true">
        <blockquote>
          <p>줄여도 괜찮을까요? 예전에는 160까지 올라갔었는데.</p>
          <p>
            그래서 2주 동안 <mark>아침저녁으로 혈압을 적어 오시면</mark> 좋겠어요.
          </p>
          <p>네, 그렇게 해 볼게요.</p>
        </blockquote>
        <p className="written">
          <strong>2주 동안 아침저녁으로 혈압을 기록해 오기로 함</strong>
        </p>
      </div>
      {children}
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

function Input({ label, hint, ...rest }: { label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  const id = `f-${rest.name}`;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" aria-describedby={hint ? `${id}-hint` : undefined} {...rest} />
      {hint && (
        <p className="hint" id={`${id}-hint`}>
          {hint}
        </p>
      )}
    </div>
  );
}

const Problem = ({ text }: { text: string }) => (
  <p className="problem" role="alert" hidden={!text}>
    {text}
  </p>
);

export function SignInPage({ place, company, onDone }: { place: string; company: boolean; onDone: () => void }) {
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const { error, busy, submit } = useSend(() => api.post("/login", { login: login.trim(), password }), onDone);
  return (
    <Door>
      <form onSubmit={submit}>
        <h1>{place ? `${place} Synopsis` : "Synopsis"}</h1>
        {company && <p>회사 PC에 로그인할 때 쓰는 아이디와 비밀번호로 들어올 수 있습니다.</p>}
        <Input label="아이디" name="login" autoComplete="username" autoCapitalize="none" autoFocus required value={login} onChange={(e) => setLogin(e.target.value)} />
        <Input label="비밀번호" name="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        <Problem text={error} />
        <button className="btn" disabled={busy}>
          로그인
        </button>
        <p className="quiet small">{company ? "비밀번호를 잊었으면 회사 전산 담당자에게 물어보세요." : "비밀번호를 잊었으면 관리자에게 초기화를 부탁하세요."}</p>
      </form>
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
    <Door>
      <form onSubmit={submit}>
        <h1>Synopsis를 처음 켰습니다</h1>
        <p>관리자 계정을 만들면 바로 쓸 수 있습니다. 다른 사람은 나중에 관리 화면에서 추가합니다.</p>
        <Input label="기관 이름" hint="로그인 화면과 내보낸 문서에 나옵니다. 비워 둬도 됩니다." maxLength={60} {...field("place")} />
        <Input label="이름" autoComplete="name" required maxLength={60} {...field("name")} />
        <Input label="아이디" hint="영문, 숫자, 점, 밑줄" autoComplete="username" autoCapitalize="none" required pattern="[A-Za-z0-9._\-]{2,40}" {...field("login")} />
        <Input label="비밀번호" hint="10자 이상" type="password" autoComplete="new-password" required minLength={10} {...field("password")} />
        <Problem text={error} />
        <button className="btn" disabled={busy}>
          관리자 계정 만들기
        </button>
      </form>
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
      <Input label="새 비밀번호" hint="10자 이상" name="next" type="password" autoComplete="new-password" required minLength={10} value={next} onChange={(e) => setNext(e.target.value)} />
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
    <Door>
      <form onSubmit={submit}>
        <h1>비밀번호를 정해 주세요</h1>
        <p>관리자가 준 비밀번호는 한 번만 쓸 수 있습니다.</p>
        {fields}
        <button className="btn" disabled={busy}>
          비밀번호 바꾸기
        </button>
      </form>
    </Door>
  );
}
