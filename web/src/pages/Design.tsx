import { useState } from "react";
import { Icon } from "../parts/Icon";
import { Lanes, MiniLanes } from "../parts/Lanes";
import type { Utterance } from "../types";

const COLOURS = [
  ["--act", "누를 수 있는 것"],
  ["--mark", "근거"],
  ["--seal", "녹음 중, 되돌릴 수 없는 일"],
  ["--doubt", "사람이 봐야 하는 곳"],
  ["--rule", "원문 여백선"],
  ["--ink", "글"],
  ["--paper", "쓴 것이 놓이는 종이"],
  ["--paper-said", "말한 것이 놓이는 종이"],
  ["--desk", "종이 뒤"],
];
const TALK: Utterance[] = [
  [0, 9, 0],
  [10, 24, 1],
  [25, 30, 0],
  [31, 58, 1],
  [59, 72, 0],
  [73, 76, 1],
  [77, 100, 0],
].map(([start, end, speaker], id) => ({ id, start_ms: start! * 1000, end_ms: end! * 1000, speaker: speaker!, text: "", translated: "", hidden: 0, edited: 0 }));

/** The parts of the design system, live. The reasons are in docs/DESIGN.md. */
export function DesignPage() {
  const [lit, setLit] = useState(true);
  return (
    <main className="wrap stack" style={{ gap: "4.8rem" }}>
      <header>
        <h1>Synopsis 디자인 시스템</h1>
        <p>말한 것은 명조로, 쓴 것은 고딕으로. 색은 저마다 한 가지 뜻만 가집니다.</p>
      </header>
      <section className="stack">
        <h2>색</h2>
        <ul className="swatches">
          {COLOURS.map(([name, meaning]) => (
            <li key={name}>
              <i style={{ background: `var(${name})` }} />
              <strong>{meaning}</strong>
              <span className="quiet small">{name}</span>
            </li>
          ))}
        </ul>
        <div className="row">
          {Array.from({ length: 8 }, (_, i) => (
            <strong key={i} style={{ color: `var(--s${i})` }}>
              화자 {i + 1}
            </strong>
          ))}
        </div>
      </section>
      <section className="stack">
        <h2>글꼴</h2>
        <div className="spread" style={{ gridTemplateColumns: "1fr 1fr" }}>
          <div className="sheet">
            <p className="gist">암로디핀을 5mg으로 줄이고 2주 뒤에 다시 봄.</p>
            <p>사람이나 기계가 쓴 것. IBM Plex Sans KR</p>
          </div>
          <div className="sheet" style={{ background: "var(--paper-said)" }}>
            <p className="said">그럼 약을 반으로 줄여 볼게요. 두 주 뒤에 다시 오세요.</p>
            <p className="said">입에서 나온 말. Noto Serif KR</p>
          </div>
        </div>
      </section>
      <section className="stack">
        <h2>대화 띠</h2>
        <div className="sheet stack">
          <Lanes utterances={TALK} lanes={[0, 1]} length={100_000} lit={new Set(lit ? [3] : [])} />
          <div style={{ width: "24rem" }}>
            <MiniLanes shape={[1, 2, 2, 1, 2, 2, 2, 1, 1, 2, 1, 1]} />
          </div>
        </div>
      </section>
      <section className="stack">
        <h2>근거 잇기</h2>
        <div className="sheet">
          <div className={lit ? "item lit" : "item"}>
            <input type="checkbox" aria-label="확인함" />
            <button type="button" className="text" aria-pressed={lit} onClick={() => setLit(!lit)}>
              <span>혈압이 140을 넘는 날이 3일 이어지면 바로 오기로 함</span>
            </button>
            <span />
            <p className="doubt">원문에서 확인되지 않는 숫자: 140</p>
          </div>
        </div>
      </section>
      <section className="stack">
        <h2>누르는 것</h2>
        <div className="sheet stack">
          <div className="row">
            <button type="button" className="btn">
              <Icon name="mic" /> 녹음 시작
            </button>
            <button type="button" className="btn plain">
              취소
            </button>
            <button type="button" className="btn bare">
              휴지통
            </button>
            <button type="button" className="btn stop">
              녹음 끝내기
            </button>
            <button type="button" className="btn" disabled>
              저장
            </button>
          </div>
          <div className="field" style={{ maxWidth: "40rem" }}>
            <label htmlFor="sample">제목</label>
            <input id="sample" className="input" defaultValue="3분기 납품 회의" />
          </div>
          <div className="choices">
            {["보통", "크게", "아주 크게"].map((n, i) => (
              <label key={n} className="choice">
                <input type="radio" name="sample" defaultChecked={!i} />
                <span>{n}</span>
              </label>
            ))}
          </div>
          <p className="notice">원문을 고쳤습니다. 아래 정리는 고치기 전 원문으로 쓴 것입니다.</p>
        </div>
      </section>
    </main>
  );
}
