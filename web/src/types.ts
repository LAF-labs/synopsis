export type Shape = "list" | "tasks" | "timeline";
export type Extra = Partial<Record<"who" | "due" | "when", string>>;

export interface Section {
  key: string;
  title: string;
  guide: string;
  shape: Shape;
}

export interface Form {
  id: string;
  name: string;
  about: string;
  roles: string[];
  sections: Section[];
  tone: "note" | "letter";
  builtin: boolean;
  shared: boolean;
  mine: boolean;
  owner_name?: string;
}

export interface User {
  id: string;
  login: string;
  name: string;
  role: "admin" | "member";
  must_change: number;
  company: number; // the password is kept in the company directory
}

export interface Settings {
  trash_days: number;
  audio_days: number;
  record_days: number;
  consent_required: boolean;
  place: string;
}

export interface Start {
  setup: boolean;
  company: "" | "password" | "sso"; // how company accounts sign in
  user: User | null;
  place: string;
  version: string;
  settings?: Settings;
}

export type Status = "new" | "recording" | "paused" | "working" | "ready" | "failed";

export interface Entry {
  id: string;
  brief: string; // title and summary, unless words were left out since they were written
  title: string;
  gist: string;
  status: Status;
  step: string;
  progress: number;
  recorded_at: number;
  duration_ms: number;
  deleted_at: number | null;
  form: string;
  form_id: string;
  mine: boolean;
  owner_name: string;
  items: number;
  checked: number;
  shape: number[];
  hit?: { id: number; start_ms: number; text: string } | null;
}

export interface Speaker {
  idx: number;
  name: string;
  guess: string;
}

export interface Utterance {
  id: number;
  start_ms: number;
  end_ms: number;
  speaker: number | null;
  text: string;
  translated: string;
  hidden: number;
  edited: number;
  doubt?: string; // the numbers may be misheard
  other?: string | null; // what the other model heard then
}

export interface Note {
  id: number;
  at_ms: number;
  kind: "memo" | "flag";
  text: string;
  by: string;
}

export interface Item {
  id: number;
  sheet: number; // 0: the note of the record itself
  section: string;
  text: string;
  extra: Extra;
  cites: number[];
  flags: string[];
  edited: number;
  checked_at: number | null;
  checked_by: string | null;
}

export interface Answer {
  id: number;
  question: string;
  answer: { text: string; cites: number[]; flags: string[] }[];
  created_at: number;
}

export interface Passage {
  id: number;
  start_ms: number;
  title: string;
  points: { text: string; cites: number[]; flags: string[] }[];
}

type Written = Pick<Form, "id" | "name" | "roles" | "sections" | "tone">;

/** Another paper from the same talk. */
export interface Sheet {
  id: number;
  form: Written;
  gist: string;
  stale: number;
  error: string;
}

/** `note`: what was written, without the words behind it. */
export type Access = "own" | "edit" | "view" | "note";

export interface Folder {
  id: string;
  name: string;
  about: string;
  owner_name: string;
  access: Access;
  records: number;
  members: number;
}

export interface Found {
  question: string;
  records: number;
  answer: {
    text: string;
    flags: string[];
    sources: { record_id: string; title: string; recorded_at: number; utterance: number; start_ms: number; speaker: string; text: string }[];
  }[];
}

export interface RecordData {
  id: string;
  title: string;
  gist: string;
  status: Status;
  step: string;
  progress: number;
  error: string;
  recorded_at: number;
  duration_ms: number;
  speakers_hint: number;
  joined_ms: number; // where the new part starts while the record is being continued
  context: string;
  stale: number;
  noisy: number;
  audio: "none" | "kept" | "deleted";
  access: Access;
  other_language: string;
  folders: Pick<Folder, "id" | "name">[];
  owner_name: string;
  form: Written;
  consent: { told?: boolean; how?: string; by?: string };
  speakers: Speaker[];
  utterances: Utterance[];
  notes: Note[];
  items: Item[];
  questions: Answer[];
  passages: Passage[];
  sheets: Sheet[];
  pending: string[];
  unheard: boolean; // the numbers were not compared with a second hearing
}
