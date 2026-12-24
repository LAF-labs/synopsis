import { type FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Dialog } from "../parts/Dialog";
import { Icon } from "../parts/Icon";
import { fail, say } from "../parts/toast";

interface Term {
  id: number;
  word: string;
  misheard: string[];
  about: string;
}
const split = (text: string) => text.split(",").map((w) => w.trim()).filter(Boolean);

export function WordsPage() {
  const [terms, setTerms] = useState<Term[] | null>(null);
  const [word, setWord] = useState("");
  const [misheard, setMisheard] = useState("");
  const [open, setOpen] = useState<Term | null>(null);
  const [query, setQuery] = useState("");
  const load = useCallback(() => api.get<Term[]>("/terms").then(setTerms, fail), []);
  useEffect(() => void load(), [load]);
  const add = (e: FormEvent) => {
    e.preventDefault();
    api.post("/terms", { word, misheard: split(misheard) }).then(() => {
      setWord("");
      setMisheard("");
      void load();
    }, fail);
  };
  const shown = terms?.filter((t) => [t.word, t.about, ...t.misheard].some((w) => w.includes(query.trim())));
  return (
    <main className="wrap slim">
      <div className="head">
        <div>
          <h1>낱말</h1>
          <p className="quiet">사람 이름, 약 이름, 사건 이름처럼 자주 나오는 말을 알려 주면 더 정확하게 받아씁니다. 모두가 함께 씁니다.</p>
        </div>
      </div>
      <div className="sheet stack">
        <form className="three" onSubmit={add}>
          <label className="field">
            <span className="label">바른 말</span>
            <input className="input" required maxLength={40} placeholder="예: 암로디핀" value={word} onChange={(e) => setWord(e.target.value)} />
          </label>
          <label className="field">
            <span className="label">잘못 들리는 말 (선택)</span>
            <input className="input" placeholder="예: 암로디빈, 암노디핀" value={misheard} onChange={(e) => setMisheard(e.target.value)} />
          </label>
          <button className="btn">더하기</button>
        </form>
        {(terms?.length ?? 0) > 12 && (
          <input className="input" type="search" aria-label="낱말 찾기" placeholder="낱말 찾기" value={query} onChange={(e) => setQuery(e.target.value)} />
        )}
        {terms?.length === 0 && <p className="quiet">아직 넣은 낱말이 없습니다. 기록에서 ‘낱말 한꺼번에 바꾸기’를 해도 여기에 쌓입니다.</p>}
        <ul className="plain-list">
          {shown?.map((t) => (
            <li key={t.id} className="listed">
              <div>
                <strong>{t.word}</strong>
                {t.misheard.length > 0 && <span className="quiet"> ← {t.misheard.join(", ")}</span>}
                {t.about && <p className="quiet small">{t.about}</p>}
              </div>
              <button type="button" className="btn bare small" aria-label={`${t.word} 고치기`} onClick={() => setOpen(t)}>
                <Icon name="pen" size={18} />
              </button>
            </li>
          ))}
        </ul>
      </div>
      {open && (
        <Edit
          term={open}
          onClose={(changed) => {
            setOpen(null);
            if (changed) void load();
          }}
        />
      )}
    </main>
  );
}

function Edit({ term, onClose }: { term: Term; onClose: (changed: boolean) => void }) {
  const [word, setWord] = useState(term.word);
  const [misheard, setMisheard] = useState(term.misheard.join(", "));
  const [about, setAbout] = useState(term.about);
  const save = () => api.put(`/terms/${term.id}`, { word, misheard: split(misheard), about }).then(() => onClose(true), fail);
  const remove = () =>
    api.delete(`/terms/${term.id}`).then(() => {
      say(`‘${term.word}’ 낱말을 뺐습니다`, () => void api.post("/terms", term).then(() => location.reload(), fail));
      onClose(true);
    }, fail);
  return (
    <Dialog title="낱말 고치기" submit="저장" onSubmit={save} onClose={() => onClose(false)}>
      <label className="field">
        <span className="label">바른 말</span>
        <input className="input" required maxLength={40} value={word} onChange={(e) => setWord(e.target.value)} />
      </label>
      <label className="field">
        <span className="label">잘못 들리는 말</span>
        <input className="input" value={misheard} onChange={(e) => setMisheard(e.target.value)} />
        <span className="hint">쉼표로 나눕니다. 다음 기록부터 이 말이 나오면 바른 말로 바꿉니다.</span>
      </label>
      <label className="field">
        <span className="label">설명</span>
        <input className="input" maxLength={120} value={about} onChange={(e) => setAbout(e.target.value)} />
      </label>
      <button type="button" className="btn bare danger" style={{ justifySelf: "start" }} onClick={remove}>
        낱말 빼기
      </button>
    </Dialog>
  );
}
