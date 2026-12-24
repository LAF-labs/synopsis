import { type FormEvent, useEffect, useRef, useState } from "react";
import { Icon } from "../parts/Icon";
import type { Answer } from "../types";

const IDEAS: Record<string, string[]> = {
  meeting: ["누가 무엇을 언제까지 하기로 했나요?", "아직 정하지 못한 것은?", "걱정하거나 반대한 사람이 있었나요?"],
  clinic: ["약이 어떻게 바뀌었나요?", "다시 와야 하는 경우는?", "환자가 걱정한 것은?"],
  legal: ["날짜와 금액이 나온 말은?", "의뢰인이 준비할 것은?", "아직 확인하지 못한 사실은?"],
};
/** What people of this trade usually ask, for those who do not know where to start. */
export const ideas = (form: string) => IDEAS[form] ?? ["가장 중요한 이야기는?", "하기로 약속한 일은?", "걱정하거나 바라는 것은?"];

/** Questions about one talk. The answers use only what was said, and show where. */
export function AskBox({ title, about, ideas = [], answers, onAsk, onPick, onDelete }: {
  title: string;
  about?: string;
  ideas?: string[];
  answers: Answer[];
  onAsk: (question: string) => Promise<boolean>;
  onPick: (cites: number[]) => void;
  onDelete?: (id: number) => void;
}) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState("");
  const end = useRef<HTMLFormElement>(null);
  const ask = async (q: string) => {
    if (q.length < 2 || busy) return;
    setBusy(q);
    setQuestion("");
    if (!(await onAsk(q))) setQuestion(q);
    setBusy("");
  };
  const send = (e: FormEvent) => {
    e.preventDefault();
    void ask(question.trim());
  };
  const many = answers.length + (busy ? 1 : 0);
  const before = useRef(many);
  useEffect(() => {
    if (many > before.current) end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    before.current = many;
  }, [many]);
  const left = ideas.filter((i) => i !== busy && !answers.some((a) => a.question === i));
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
          <span className="quiet thinking">원문을 읽는 중</span>
        </p>
      )}
      {left.length > 0 && !busy && (
        <div className="ideas">
          {left.map((i) => (
            <button key={i} type="button" className="chip" onClick={() => ask(i)}>
              {i}
            </button>
          ))}
        </div>
      )}
      <form ref={end} onSubmit={send}>
        <input
          className="input"
          aria-label="질문"
          placeholder="궁금한 것을 적어 주세요"
          maxLength={500}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button className="btn" disabled={!!busy || question.trim().length < 2}>
          묻기
        </button>
      </form>
    </section>
  );
}
