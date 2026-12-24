import { type RefObject, useId } from "react";

interface Props {
  told: boolean;
  onTold: (told: boolean) => void;
  missed: boolean; // tried to start without telling people
  box: RefObject<HTMLInputElement | null>;
}

/** What to say before recording, and whether it was said. */
export function Told({ told, onTold, missed, box }: Props) {
  const problem = useId();
  return (
    <div className="field">
      <span className="label">녹음을 알리셨나요?</span>
      <p className="script">
        기록을 정확하게 남기려고 대화를 녹음하겠습니다. 녹음은 이 기관 안의 서버에만 저장되고 밖으로 나가지 않습니다. 괜찮으시겠어요?
      </p>
      <label className="tick">
        <input
          ref={box}
          type="checkbox"
          checked={told}
          aria-invalid={missed && !told}
          aria-describedby={problem}
          onChange={(e) => onTold(e.target.checked)}
        />
        <span>참석한 사람 모두에게 알리고 동의를 받았습니다</span>
      </label>
      <p id={problem} className="problem" role="alert" hidden={!missed || told}>
        녹음한다고 알린 뒤 위 칸을 눌러 주세요.
      </p>
    </div>
  );
}

export const consent = (told: boolean) => ({ told, how: told ? "시작하기 전에 말로 알리고 동의를 받음" : "" });
