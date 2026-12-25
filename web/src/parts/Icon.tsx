import {
  ArrowLeft, ArrowUp, BookOpen, Check, Copy, Ellipsis, EyeOff, FileText, Flag, Folder, List, Maximize2, MessageSquare, Mic, PanelLeft, Pause, Pencil,
  Play, Plus, Search, Settings, SquarePen, Trash2, User, X,
} from "lucide-react";

const ICONS = {
  ask: MessageSquare,
  back: ArrowLeft,
  big: Maximize2,
  check: Check,
  close: X,
  copy: Copy,
  flag: Flag,
  folder: Folder,
  form: FileText,
  hide: EyeOff,
  list: List,
  mic: Mic,
  more: Ellipsis,
  new: SquarePen,
  pause: Pause,
  pen: Pencil,
  person: User,
  play: Play,
  plus: Plus,
  search: Search,
  send: ArrowUp,
  side: PanelLeft,
  trash: Trash2,
  tune: Settings,
  word: BookOpen,
};
export type IconName = keyof typeof ICONS;

/** Lucide, always 16px. Without words beside it the button carries a label. */
export function Icon({ name }: { name: IconName }) {
  const Shape = ICONS[name];
  return <Shape className="i" aria-hidden="true" />;
}
