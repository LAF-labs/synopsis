import { useCallback, useEffect, useState } from "react";
import { useHere } from "../App";
import { api } from "../api";
import { moment, size } from "../format";
import { Bar, Choice } from "../parts/Bar";
import { Dialog } from "../parts/Dialog";
import { fail, say } from "../parts/toast";
import { Link } from "../router";
import type { Settings, User } from "../types";
import { Programs } from "./Programs";

const TABS = [
  ["", "사람"],
  ["keep", "보관과 동의"],
  ["programs", "다른 프로그램"],
  ["log", "접근 기록"],
  ["system", "상태"],
] as const;

export function AdminPage({ tab }: { tab: string }) {
  return (
    <main className="main">
      <Bar title="관리" />
      <div className="body">
        <nav className="tabs under" aria-label="관리 메뉴">
          {TABS.map(([key, name]) => (
            <Link key={key} href={key ? `/admin/${key}` : "/admin"} aria-current={tab === key ? "page" : undefined}>
              {name}
            </Link>
          ))}
        </nav>
        {tab === "keep" ? <Keep /> : tab === "programs" ? <Programs /> : tab === "log" ? <AccessLog /> : tab === "system" ? <System /> : <Users />}
      </div>
    </main>
  );
}

interface Person extends User {
  active: number;
  records: number;
  last_login: number | null;
}

/** A password to hand over once: easy to read out loud, long enough to resist guessing. */
function suggest(): string {
  const letters = "abcdefghjkmnpqrstuvwxyz23456789";
  const pick = crypto.getRandomValues(new Uint32Array(16));
  return [...pick].map((n, i) => (i && i % 4 === 0 ? "-" : "") + letters[n % letters.length]).join("");
}

function Users() {
  const { user: me } = useHere();
  const [people, setPeople] = useState<Person[]>([]);
  const [open, setOpen] = useState<Person | "new" | null>(null);
  const load = useCallback(() => api.get<Person[]>("/admin/users").then(setPeople, fail), []);
  useEffect(() => void load(), [load]);
  return (
    <>
      <div className="scroll">
        <table className="table">
          <thead>
            <tr>
              <th>이름</th>
              <th>아이디</th>
              <th>권한</th>
              <th className="n wide">기록</th>
              <th className="wide">마지막 로그인</th>
            </tr>
          </thead>
          <tbody>
            {people.map((p) => (
              <tr key={p.id} className={p.active ? undefined : "dim"} onClick={() => setOpen(p)}>
                <td>
                  <button type="button">{p.name}</button>
                </td>
                <td>{p.login}</td>
                <td>{!p.active ? "막음" : p.role === "admin" ? "관리자" : "사용자"}</td>
                <td className="n wide">{p.records}</td>
                <td className="num dim wide">{p.last_login ? moment(p.last_login) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button type="button" className="btn main-action below" onClick={() => setOpen("new")}>
        사람 추가
      </button>
      {open && (
        <PersonDialog
          person={open === "new" ? null : open}
          self={open !== "new" && open.id === me.id}
          onClose={(changed) => {
            setOpen(null);
            if (changed) void load();
          }}
        />
      )}
    </>
  );
}

function PersonDialog({ person, self, onClose }: { person: Person | null; self: boolean; onClose: (changed: boolean) => void }) {
  const [name, setName] = useState(person?.name ?? "");
  const [login, setLogin] = useState("");
  const [role, setRole] = useState<User["role"]>(person?.role ?? "member");
  const [active, setActive] = useState(!!(person?.active ?? 1));
  const [password, setPassword] = useState(person ? "" : suggest);
  const [done, setDone] = useState(false);
  const save = () => {
    const work = person
      ? api.patch(`/admin/users/${person.id}`, {
          name,
          ...(self ? {} : { role, active }),
          ...(password ? { password } : {}),
        })
      : api.post("/admin/users", { login, name, role, password });
    work.then(() => (password ? setDone(true) : onClose(true)), fail);
  };
  if (done)
    return (
      <Dialog title="비밀번호 전하기" onClose={() => onClose(true)}>
        <p>{person?.login ?? login}</p>
        <p className="secret num">{password}</p>
        <p className="state look">창을 닫으면 다시 볼 수 없습니다</p>
      </Dialog>
    );
  return (
    <Dialog title={person ? `${person.name}님` : "사람 추가"} submit={person ? "저장" : "추가"} onSubmit={save} onClose={() => onClose(false)}>
      <label className="field">
        <span>이름</span>
        <input className="input" required autoFocus maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      {!person && (
        <label className="field">
          <span>아이디</span>
          <input
            className="input"
            required
            pattern="[A-Za-z0-9._\-]{2,40}"
            title="영문, 숫자, 점, 밑줄, 붙임표로 두 글자 이상"
            placeholder="영문, 숫자"
            autoCapitalize="none"
            value={login}
            onChange={(e) => setLogin(e.target.value)}
          />
        </label>
      )}
      {!self && (
        <div className="field">
          <span>권한</span>
          <Choice
            name="권한"
            value={role}
            options={[
              ["member", "사용자"],
              ["admin", "관리자"],
            ]}
            onChange={setRole}
          />
        </div>
      )}
      {person && !self && (
        <>
          <label className="tick">
            <input type="checkbox" checked={!active} onChange={(e) => setActive(!e.target.checked)} />
            <span>로그인 막기</span>
          </label>
          {!person.company && (
            <label className="tick">
              <input type="checkbox" checked={!!password} onChange={(e) => setPassword(e.target.checked ? suggest() : "")} />
              <span>비밀번호 새로 만들기</span>
            </label>
          )}
        </>
      )}
    </Dialog>
  );
}

function Keep() {
  const { settings, refresh } = useHere();
  const change = (part: Partial<Settings>) =>
    api.patch("/admin/settings", part).then(() => {
      refresh();
      say("저장했습니다");
    }, fail);
  const [place, setPlace] = useState(settings.place);
  const [risky, setRisky] = useState<Partial<Settings> | null>(null);
  const pick = (key: "trash_days" | "audio_days" | "record_days", title: string, values: [number, string][]) => (
    <div className="field">
      <label htmlFor={key}>{title}</label>
      <select
        id={key}
        className="input"
        value={settings[key]}
        onChange={(e) => {
          const value = Number(e.target.value);
          // A shorter period deletes what is older than it, within the hour.
          const shorter = value > 0 && (settings[key] === 0 || value < settings[key]);
          if (shorter) setRisky({ [key]: value });
          else void change({ [key]: value });
        }}
      >
        {values.map(([value, name]) => (
          <option key={value} value={value}>
            {name}
          </option>
        ))}
      </select>
    </div>
  );
  return (
    <div className="form page">
      <form
        className="field"
        onSubmit={(e) => {
          e.preventDefault();
          void change({ place });
        }}
      >
        <label htmlFor="place">기관 이름</label>
        <div className="row">
          <input id="place" className="input" maxLength={60} value={place} onChange={(e) => setPlace(e.target.value)} />
          <button className="btn" disabled={place === settings.place}>
            저장
          </button>
        </div>
      </form>
      {pick("audio_days", "음성 보관", [
        [0, "계속 보관"],
        [1, "하루"],
        [7, "7일"],
        [30, "30일"],
        [90, "90일"],
        [365, "1년"],
      ])}
      {pick("record_days", "기록 보관", [
        [0, "계속 보관"],
        [30, "30일"],
        [90, "90일"],
        [365, "1년"],
        [1095, "3년"],
        [1825, "5년"],
        [3650, "10년"],
      ])}
      {pick("trash_days", "휴지통 보관", [
        [1, "하루"],
        [7, "7일"],
        [14, "14일"],
        [30, "30일"],
      ])}
      <label className="tick">
        <input type="checkbox" checked={settings.consent_required} onChange={(e) => change({ consent_required: e.target.checked })} />
        <span>동의를 받아야 녹음 시작</span>
      </label>
      {risky && (
        <Dialog
          title="보관 기간을 줄일까요?"
          danger
          submit="줄이고 지우기"
          onSubmit={() => {
            void change(risky);
            setRisky(null);
          }}
          onClose={() => setRisky(null)}
        >
          <p>모든 사람의 기록에 적용됩니다. 새 기간보다 오래된 것은 한 시간 안에 지워지고, 되돌릴 수 없습니다.</p>
          {!!risky.record_days && <p>법으로 정한 보관 기간이 있는지 먼저 확인하세요.</p>}
        </Dialog>
      )}
    </div>
  );
}

interface Entry {
  id: number;
  at: number;
  user_name: string;
  label: string;
  record_id: string | null;
  detail: string;
  ip: string;
}

function AccessLog() {
  const [rows, setRows] = useState<Entry[]>([]);
  const [actions, setActions] = useState<Record<string, string>>({});
  const [people, setPeople] = useState<Person[]>([]);
  const [action, setAction] = useState("");
  const [person, setPerson] = useState("");
  const [more, setMore] = useState(false);
  const load = useCallback(
    (before = 0) =>
      api
        .get<{ rows: Entry[]; actions: Record<string, string> }>(`/admin/audit?${new URLSearchParams({ before: `${before}`, action, person })}`)
        .then((r) => {
          setRows((old) => (before ? [...old, ...r.rows] : r.rows));
          setActions(r.actions);
          setMore(r.rows.length === 100);
        }, fail),
    [action, person],
  );
  useEffect(() => void load(), [load]);
  useEffect(() => void api.get<Person[]>("/admin/users").then(setPeople, fail), []);
  const check = () =>
    api
      .get<{ broken_at: number | null; rows: number }>("/admin/audit/check")
      .then(
        (r) => say(r.broken_at === null ? `접근 기록 ${r.rows}줄이 모두 온전합니다` : `${r.broken_at}번 줄부터 누가 고치거나 지운 흔적이 있습니다`),
        fail,
      );
  return (
    <>
      <div className="row under">
          <select className="btn" aria-label="사람" value={person} onChange={(e) => setPerson(e.target.value)}>
            <option value="">모든 사람</option>
            {people.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <select className="btn" aria-label="한 일" value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">모든 일</option>
            {Object.entries(actions).map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        <button type="button" className="btn" onClick={check}>
          고친 흔적 검사
        </button>
      </div>
      <div className="scroll">
        <table className="table">
          <thead>
            <tr>
              <th>때</th>
              <th>사람</th>
              <th>한 일</th>
              <th className="grow">자세히</th>
              <th className="wide">기록</th>
              <th className="wide">접속 주소</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="num dim">
                  {moment(r.at)}
                </td>
                <td>{r.user_name || "시스템"}</td>
                <td>{r.label}</td>
                <td className="grow dim">{r.detail}</td>
                <td className="num dim wide">{r.record_id?.slice(0, 8)}</td>
                <td className="num dim wide">{r.ip}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {more && (
        <button type="button" className="btn below" onClick={() => load(rows.at(-1)?.id)}>
          더 보기
        </button>
      )}
    </>
  );
}

interface Probe {
  name: string;
  error: string | null;
}
interface Health {
  speech: Probe;
  second: Probe | null;
  speakers: Probe;
  writer: Probe;
  directory: Probe | null;
  queue: number;
  disk: { free: number; total: number; audio: number };
  records: number;
  version: string;
}

function System() {
  const [now, setNow] = useState<Health | null>(null);
  useEffect(() => void api.get<Health>("/admin/system").then(setNow, fail), []);
  if (!now) return <p className="state busy below">살펴보는 중</p>;
  const low = now.disk.free < now.disk.total * 0.1;
  const probe = (title: string, p: Probe) => (
    <tr>
      <th scope="row">{title}</th>
      <td>{p.error ? <span className="state fail">{p.error}</span> : p.name}</td>
    </tr>
  );
  return (
    <div className="scroll">
      <table className="table sums">
        <tbody>
          {probe("받아쓰기", now.speech)}
          {now.second && probe("숫자 다시 듣기", now.second)}
          {probe("화자 나누기", now.speakers)}
          {probe("정리", now.writer)}
          {now.directory && probe("회사 계정", now.directory)}
          <tr>
            <th scope="row">기다리는 일</th>
            <td className="num">{now.queue ? `${now.queue}개` : "없음"}</td>
          </tr>
          <tr>
            <th scope="row">저장 공간</th>
            <td className="num">{low ? <span className="state look">{size(now.disk.free)} 남음</span> : `${size(now.disk.free)} 남음`}</td>
          </tr>
          <tr>
            <th scope="row">버전</th>
            <td className="num">{now.version}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
