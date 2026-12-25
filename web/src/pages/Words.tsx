import { type FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Bar } from "../parts/Bar";
import { Dialog } from "../parts/Dialog";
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
    <main className="main">
      <Bar title="낱말">
        {(terms?.length ?? 0) > 12 && (
          <input className="input" type="search" aria-label="낱말 찾기" placeholder="찾기" value={query} onChange={(e) => setQuery(e.target.value)} />
        )}
      </Bar>
      <div className="body">
        <form className="add" onSubmit={add}>
          <input className="input" aria-label="바른 말" placeholder="바른 말" required maxLength={40} value={word} onChange={(e) => setWord(e.target.value)} />
          <input className="input" aria-label="잘못 들리는 말" placeholder="잘못 들리는 말" value={misheard} onChange={(e) => setMisheard(e.target.value)} />
          <button className="btn main-action">더하기</button>
        </form>
        {shown?.map((t) => (
          <button key={t.id} type="button" className="entry" onClick={() => setOpen(t)}>
            <span className="name">{t.word}</span>
            <span className="more dim">{t.misheard.join(", ")}</span>
          </button>
        ))}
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
        <span>바른 말</span>
        <input className="input" required maxLength={40} value={word} onChange={(e) => setWord(e.target.value)} />
      </label>
      <label className="field">
        <span>잘못 들리는 말</span>
        <input className="input" placeholder="쉼표로 나누기" value={misheard} onChange={(e) => setMisheard(e.target.value)} />
      </label>
      <label className="field">
        <span>설명</span>
        <input className="input" maxLength={120} value={about} onChange={(e) => setAbout(e.target.value)} />
      </label>
      <button type="button" className="btn danger start" onClick={remove}>
        낱말 빼기
      </button>
    </Dialog>
  );
}
