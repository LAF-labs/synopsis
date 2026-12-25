import { Fragment } from "react";
import { Dialog } from "./Dialog";

const control = /Mac|iP/.test(navigator.platform) ? "⌘" : "Ctrl";
const KEYS: [string, [string, string][]][] = [
  ["어디서나", [[`${control} K`, "찾기"], ["?", "단축키"]]],
  [
    "기록",
    [
      ["스페이스", "듣기, 멈추기"],
      ["← →", "5초 이동"],
      ["J K", "다음 줄, 앞 줄"],
      ["X", "확인함"],
    ],
  ],
  ["녹음", [["M", "중요 표시"]]],
];

export function Shortcuts({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="단축키" onClose={onClose}>
      <dl className="keys">
        {KEYS.map(([place, keys]) => (
          <Fragment key={place}>
            <dt className="small dim">{place}</dt>
            {keys.map(([press, what]) => (
              <dd key={what}>
                {what} <kbd>{press}</kbd>
              </dd>
            ))}
          </Fragment>
        ))}
      </dl>
    </Dialog>
  );
}
