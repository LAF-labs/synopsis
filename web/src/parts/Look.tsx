import { useState } from "react";
import { Choice } from "./Bar";
import { Dialog } from "./Dialog";

export function Look({ onClose }: { onClose: () => void }) {
  const [look, setLook] = useState<{ size?: string; theme?: string }>(() => JSON.parse(localStorage.getItem("synopsis.look") ?? "{}"));
  const change = (part: typeof look) => {
    const now = { ...look, ...part };
    localStorage.setItem("synopsis.look", JSON.stringify(now));
    window.dispatchEvent(new Event("synopsis:look"));
    setLook(now);
  };
  return (
    <Dialog title="화면 설정" onClose={onClose}>
      <div className="field">
        <span>글자 크기</span>
        <Choice
          name="글자 크기"
          value={look.size ?? ""}
          options={[["", "보통"], ["large", "크게"], ["largest", "아주 크게"]]}
          onChange={(size) => change({ size })}
        />
      </div>
      <div className="field">
        <span>화면색</span>
        <Choice
          name="화면색"
          value={look.theme ?? ""}
          options={[["", "기기 설정대로"], ["light", "밝게"], ["dark", "어둡게"]]}
          onChange={(theme) => change({ theme })}
        />
      </div>
    </Dialog>
  );
}
