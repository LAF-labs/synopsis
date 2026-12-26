import type { Extra, Speaker } from "./types";

export function clock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const two = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600);
  return h ? `${h}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}` : `${two(Math.floor(s / 60))}:${two(s % 60)}`;
}

export function length(ms: number): string {
  const minutes = Math.round(ms / 60000);
  if (minutes < 1) return `${Math.max(1, Math.round(ms / 1000))}초`;
  return minutes < 60 ? `${minutes}분` : `${Math.floor(minutes / 60)}시간 ${minutes % 60 ? `${minutes % 60}분` : ""}`.trim();
}

const DAY = new Intl.DateTimeFormat("ko-KR", { month: "long", day: "numeric", weekday: "long" });
const DAY_YEAR = new Intl.DateTimeFormat("ko-KR", { year: "numeric", month: "long", day: "numeric", weekday: "long" });
const TIME = new Intl.DateTimeFormat("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const FULL = new Intl.DateTimeFormat("ko-KR", {
  year: "numeric",
  month: "long",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export function day(seconds: number): string {
  const date = new Date(seconds * 1000);
  const today = new Date();
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const ago = Math.round((start(today) - start(date)) / 86_400_000);
  const name = (date.getFullYear() === today.getFullYear() ? DAY : DAY_YEAR).format(date);
  if (ago === 0) return `오늘, ${name}`;
  if (ago === 1) return `어제, ${name}`;
  return name;
}
/** A day as the heading of a list. */
export const heading = (seconds: number) => day(seconds).split(",")[0] ?? "";
export const time = (seconds: number) => TIME.format(seconds * 1000);
export const moment = (seconds: number) => FULL.format(seconds * 1000);

export function size(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let n = bytes;
  while (n >= 1000 && i < units.length - 1) {
    n /= 1000;
    i++;
  }
  return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)}${units[i]}`;
}

export function speakerName(speakers: Speaker[], index: number | null): string {
  return speakers.find((s) => s.idx === (index ?? 0))?.name || `화자 ${(index ?? 0) + 1}`;
}
export const speakerColor = (index: number | null) => `var(--voice${(index ?? 0) % 8})`;

/** 화자 2, 15일까지 */
export function whoDue(extra: Extra): string {
  const due = extra.due && (extra.due.endsWith("까지") ? extra.due : `${extra.due}까지`);
  return [extra.who, due].filter(Boolean).join(", ");
}

/** 을/를, 이/가 and the like, by the last letter of the word before. */
export function josa(word: string, withEnd: string, withoutEnd: string): string {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  return word + (code >= 0 && code < 11172 && code % 28 ? withEnd : withoutEnd);
}
