import { type FormEvent, useState } from "react";
import { Icon } from "../parts/Icon";
import type { Answer } from "../types";

/** Questions about one talk. The answers use only what was said, and show where. */
export function AskBox({ title, about, answers, onAsk, onPick, onDelete }: {
  title: string;
  about?: string;
  answers: Answer[];
  onAsk: (question: string) => Promise<boolean>;
  onPick: (cites: number[]) => void;
  onDelete?: (id: number) => void;
}) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState("");
  const ask = async (e: FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (q.length < 2 || busy) return;
    setBusy(q);
    setQuestion("");
    if (!(await onAsk(q))) setQuestion(q);
    setBusy("");
  };
  return (
    <section className="ask" aria-labelledby="ask">
      <h2 id="ask">{title}</h2>
      {about && <p className="quiet small">{about}</p>}
      {answers.map((q) => (
        <article key={q.id} className="answer">
          <header className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
            <strong>{q.question}</strong>
            {onDelete && (
              <button type="button" className="btn bare small" aria-label="질문 지우기" onClick={() => onDelete(q.id)}>
                <Icon name="close" size={16} />
              </button>
            )}
          </header>
          {!q.answer.length && <p>이 대화에서는 나오지 않은 이야기입니다.</p>}
          {q.answer.map((a) => (
            <div key={a.text} className="item free">
              <button type="button" className="text" title="근거가 된 말 보기" onClick={() => onPick(a.cites)}>
                <span>{a.text}</span>
              </button>
              {a.flags.map((f) => (
                <p key={f} className="doubt">
                  {f}
                </p>
              ))}
            </div>
          ))}
        </article>
      ))}
      {busy && (
        <p className="answer" role="status">
          <strong>{busy}</strong>
          <br />
          <span className="quiet">원문을 읽는 중</span>
        </p>
      )}
      <form onSubmit={ask}>
        <input
          className="input"
          aria-label="질문"
          placeholder="예: 다음까지 준비할 것은?"
          maxLength={500}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button className="btn plain" disabled={!!busy || question.trim().length < 2}>
          묻기
        </button>
      </form>
    </section>
  );
}
