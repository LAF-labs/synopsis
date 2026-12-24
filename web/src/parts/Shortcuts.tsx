import { Dialog } from "./Dialog";

const control = /Mac|iP/.test(navigator.platform) ? "⌘" : "Ctrl";
const KEYS: [string, [string[], string][]][] = [
  [
    "어디서나",
    [
      [[control, "K"], "기록 찾기, 새 기록 시작하기"],
      [["?"], "이 안내 열기"],
    ],
  ],
  [
    "기록을 볼 때",
    [
      [["스페이스"], "듣기, 멈추기"],
      [["←"], "5초 앞으로 돌아가기"],
      [["→"], "5초 건너뛰기"],
      [["J"], "정리의 다음 줄과 그 근거 보기"],
      [["K"], "정리의 앞 줄과 그 근거 보기"],
      [["X"], "보고 있는 줄을 확인함으로 바꾸기"],
    ],
  ],
  ["녹음할 때", [[["M"], "방금 한 말에 중요 표시"]]],
];

export function Shortcuts({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="자판으로 쓰기" onClose={onClose}>
      {KEYS.map(([place, keys]) => (
        <section key={place} className="keys">
          <h3>{place}</h3>
          <dl>
            {keys.map(([press, what]) => (
              <div key={what}>
                <dd>{what}</dd>
                <dt>
                  {press.map((k) => (
                    <kbd key={k}>{k}</kbd>
                  ))}
                </dt>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </Dialog>
  );
}
