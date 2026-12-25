import { type FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { clock, heading } from "../format";
import { Bar } from "../parts/Bar";
import { Icon } from "../parts/Icon";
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
      setFound((old) => [...old, answer]);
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
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (busy || found.length) end.current?.scrollIntoView({ block: "end" });
  }, [busy, found]);
  const send = (e: FormEvent) => {
    e.preventDefault();
    void ask(question.trim());
  };
  return (
    <main className="main">
      <Bar title="기록에 묻기">
        <select className="btn" aria-label="어디에서" value={folderId} onChange={(e) => go(e.target.value ? `/ask/${e.target.value}` : "/ask", true)}>
          <option value="">모든 기록</option>
          {folders?.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
      </Bar>
      <div className="body">
        <div className="read" aria-live="polite">
          {found.map((f, n) => (
            <section key={n} className="answer">
              <p className="said">{f.question}</p>
              {!f.answer.length && <p>기록에 나오지 않은 이야기입니다</p>}
              {f.answer.map((a) => (
                <div key={a.text} className="claim">
                  <p>{a.text}</p>
                  {a.flags.map((x) => (
                    <p key={x} className="doubt">
                      {x}
                    </p>
                  ))}
                  {a.sources.map((s) => (
                    <Link key={s.utterance} className="source" href={`/record/${s.record_id}#u${s.utterance}`}>
                      <span>
                        {s.speaker}: {s.text}
                      </span>
                      <span className="small dim">
                        {s.title}, {heading(s.recorded_at)}, {clock(s.start_ms)}
                      </span>
                    </Link>
                  ))}
                </div>
              ))}
            </section>
          ))}
          {busy && (
            <section className="answer">
              <p className="said">{busy}</p>
              <p className="state busy dim">기록을 읽는 중</p>
            </section>
          )}
          <div ref={end} />
        </div>
      </div>
      <div className="composer">
        {!found.length && !busy && (
          <div className="ideas">
            {EXAMPLES.map((q) => (
              <button key={q} type="button" onClick={() => ask(q)}>
                {q}
              </button>
            ))}
          </div>
        )}
        <Question value={question} set={setQuestion} onSend={send} busy={!!busy} main />
      </div>
    </main>
  );
}

/** The box a question is written in. Enter sends it. */
export function Question({ value, set, onSend, busy, main }: {
  value: string;
  set: (value: string) => void;
  onSend: (e: FormEvent) => void;
  busy: boolean;
  main?: boolean; // the one thing this page is for
}) {
  return (
    <form onSubmit={onSend}>
      <textarea
        aria-label="질문"
        placeholder="질문"
        rows={1}
        autoFocus={main}
        maxLength={500}
        value={value}
        onChange={(e) => set(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
          e.preventDefault();
          if (!busy) onSend(e);
        }}
      />
      <button className={main ? "btn icon main-action" : "btn icon"} aria-label="묻기" disabled={busy || value.trim().length < 2}>
        <Icon name="send" />
      </button>
    </form>
  );
}
