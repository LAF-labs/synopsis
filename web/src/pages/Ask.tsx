import { type FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { clock, day } from "../format";
import { useShelf } from "../parts/Shell";
import { fail } from "../parts/toast";
import { Link, MOVED, go } from "../router";
import type { Found } from "../types";

const EXAMPLES = ["아직 정하지 못한 일은?", "다음에 만날 때까지 하기로 한 일은?", "지난번과 달라진 점은?"];

/** One question to many talks. */
export function AskPage({ folderId }: { folderId: string }) {
  const { folders } = useShelf();
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState("");
  const [found, setFound] = useState<Found[]>([]);
  const ask = async (q: string, where = folderId) => {
    if (q.length < 2) return;
    if (busy) return setQuestion(q); // one at a time, and this one waits in the box
    setBusy(q);
    setQuestion("");
    try {
      const answer = await api.post<Found>("/records/ask", { question: q, folder_id: where });
      setFound((old) => [answer, ...old]);
    } catch (e) {
      fail(e);
      setQuestion(q);
    }
    setBusy("");
  };
  // A question that was typed into the search box, also while this page is open
  const now = useRef(ask);
  now.current = ask;
  useEffect(() => {
    const look = () => {
      const q = new URLSearchParams(location.search).get("q")?.trim();
      if (!q || !location.pathname.startsWith("/ask")) return;
      history.replaceState(history.state, "", location.pathname); // so that it is not asked again
      void now.current(q, location.pathname.split("/")[2] ?? ""); // the page is still at the folder before
    };
    look();
    window.addEventListener(MOVED, look);
    return () => window.removeEventListener(MOVED, look);
  }, []);
  const send = (e: FormEvent) => {
    e.preventDefault();
    void ask(question.trim());
  };
  return (
    <main className="wrap slim">
      <div className="head">
        <div>
          <h1>기록에 묻기</h1>
          <p className="quiet">원문을 볼 수 있는 기록에서 가까운 말을 찾아 답하고, 어느 기록의 어느 말인지 보여 줍니다.</p>
        </div>
      </div>
      <form className="stack asking" onSubmit={send}>
        <div className="field">
          <label htmlFor="where">어디에서</label>
          <select id="where" className="input" value={folderId} onChange={(e) => go(e.target.value ? `/ask/${e.target.value}` : "/ask", true)}>
            <option value="">볼 수 있는 모든 기록</option>
            {folders?.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="question">질문</label>
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input id="question" className="input" autoFocus maxLength={500} value={question} onChange={(e) => setQuestion(e.target.value)} />
            <button className="btn" disabled={!!busy || question.trim().length < 2}>
              묻기
            </button>
          </div>
          {!found.length && !busy && (
            <div className="row">
              {EXAMPLES.map((q) => (
                <button key={q} type="button" className="chip" onClick={() => ask(q)}>
                  {q}
                </button>
              ))}
            </div>
          )}
        </div>
      </form>
      <div aria-live="polite">
        {busy && (
          <section className="found">
            <h2>{busy}</h2>
            <p className="quiet thinking">기록을 읽는 중</p>
          </section>
        )}
        {found.map((f, n) => (
          <section key={found.length - n} className="found">
            <h2>{f.question}</h2>
            {!f.answer.length && (
              <p>{f.records ? `가까운 기록 ${f.records}개를 읽었지만 답이 될 말이 없습니다.` : "이 질문과 가까운 말이 나오는 기록이 없습니다."}</p>
            )}
            {f.answer.map((a) => (
              <div key={a.text} className="claim">
                <p>{a.text}</p>
                {a.flags.map((x) => (
                  <p key={x} className="doubt">
                    {x}
                  </p>
                ))}
                {a.sources.map((s) => (
                  <Link key={s.utterance} href={`/record/${s.record_id}#u${s.utterance}`}>
                    <span className="said">
                      <b>{s.speaker}</b> {s.text}
                    </span>
                    <small>
                      {s.title}, {day(s.recorded_at)}, {clock(s.start_ms)}
                    </small>
                  </Link>
                ))}
              </div>
            ))}
          </section>
        ))}
      </div>
      {found.length > 0 && <p className="quiet small">여기에서 묻고 답한 내용은 저장하지 않습니다. 이 화면을 떠나면 사라집니다.</p>}
    </main>
  );
}
