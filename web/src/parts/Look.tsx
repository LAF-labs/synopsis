import { useState } from "react";
import { Dialog } from "./Dialog";

export function Look({ onClose }: { onClose: () => void }) {
  const [look, setLook] = useState<{ size?: string; theme?: string }>(() =>
    JSON.parse(localStorage.getItem("synopsis.look") ?? "{}"),
  );
  const change = (part: typeof look) => {
    const now = { ...look, ...part };
    localStorage.setItem("synopsis.look", JSON.stringify(now));
    window.dispatchEvent(new Event("synopsis:look"));
    setLook(now);
  };
  const choice = (key: "size" | "theme", value: string, name: string) => (
    <label className="choice" key={value}>
      <input type="radio" name={key} checked={(look[key] ?? "") === value} onChange={() => change({ [key]: value })} />
      <span>{name}</span>
    </label>
  );
  return (
    <Dialog title="글자 크기와 화면색" onClose={onClose}>
      <fieldset className="field">
        <legend>글자 크기</legend>
        <div className="choices">
          {choice("size", "", "보통")}
          {choice("size", "large", "크게")}
          {choice("size", "largest", "아주 크게")}
        </div>
      </fieldset>
      <fieldset className="field">
        <legend>화면색</legend>
        <div className="choices">
          {choice("theme", "", "기기 설정대로")}
          {choice("theme", "light", "밝게")}
          {choice("theme", "dark", "어둡게")}
        </div>
      </fieldset>
      <p className="quiet small">이 브라우저에만 적용됩니다.</p>
    </Dialog>
  );
}
