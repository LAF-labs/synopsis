"""Send the example conversations through a running server and compare the result with the script.

    python scripts/evaluate.py --url http://127.0.0.1:8800 --login boss --password ... examples/*.json

Next to each script there must be a recording with the same name (see make_examples.py).
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import httpx


def letters(text: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", text.lower())


def distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(row[j] + 1, new[-1] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("scripts", nargs="+", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8800")
    parser.add_argument("--login", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--out", type=Path, help="folder for the finished records as JSON")
    args = parser.parse_args()
    http = httpx.Client(base_url=f"{args.url}/api", timeout=60)
    http.post("/login", json={"login": args.login, "password": args.password}).raise_for_status()
    waiting = {}
    for path in args.scripts:
        script = json.loads(path.read_text())
        sound = next(p for p in (path.with_suffix(".mp3"), path.with_suffix(".wav")) if p.exists())
        body = {
            "template_id": script["kind"],
            "consent": {"told": True, "how": "시험용 합성 음성"},
            "recorded_at": datetime.fromisoformat(script["recorded_at"]).timestamp(),
        }
        record_id = http.post("/records", json=body).raise_for_status().json()["id"]
        http.post(f"/records/{record_id}/upload", content=sound.read_bytes()).raise_for_status()
        waiting[record_id] = (path, script, time.time())
    while waiting:
        time.sleep(1)
        for record_id in list(waiting):
            state = http.get(f"/records/{record_id}/status").json()
            if state["status"] == "working":
                continue
            path, script, begun = waiting.pop(record_id)
            record = http.get(f"/records/{record_id}").json()
            if args.out:
                args.out.mkdir(parents=True, exist_ok=True)
                (args.out / path.name).write_text(json.dumps(record, ensure_ascii=False, indent=1))
            report(path.stem, script, record, time.time() - begun)


def report(name: str, script: dict, record: dict, seconds: float) -> None:
    said = letters("".join(text for _, text in script["turns"]))
    heard = letters("".join(u["text"] for u in record["utterances"]))
    print(f"\n== {name}: {record['status']} {record['error']} ({seconds:.0f}s for {record['duration_ms'] / 1000:.0f}s)")
    # Digits and spelled-out numbers count as errors here, so the true rate is lower.
    print(f"letters wrong: {100 * distance(said, heard) / len(said):.1f}%")
    votes: dict[int, Counter] = defaultdict(Counter)
    for u in record["utterances"]:
        best = min(
            script["turns"], key=lambda t: distance(letters(t[1]), letters(u["text"])) / max(1, len(letters(t[1])))
        )
        votes[u["speaker"]][best[0]] += 1
    guesses = {s["idx"]: s["guess"] for s in record["speakers"]}
    for speaker, names in sorted(votes.items()):
        print(f"speaker {speaker + 1} (guess: {guesses.get(speaker) or '-'}): {dict(names)}")
    order = {u["id"]: n for n, u in enumerate(record["utterances"], 1)}
    print(f"title: {record['title']}\ngist: {record['gist']}")
    for section in record["form"]["sections"]:
        print(f"[{section['title']}]")
        for i in record["items"]:
            if i["section"] == section["key"]:
                extra = " / ".join(i["extra"].values())
                print(
                    f"  - {i['text']} {f'({extra})' if extra else ''} {[order[c] for c in i['cites']]} {'; '.join(i['flags'])}"
                )


if __name__ == "__main__":
    main()
