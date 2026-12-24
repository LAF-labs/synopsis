/** Drawn for this app on a 20px grid with one line weight. Always next to words or with a label. */
const PATHS = {
  play: <path d="M6 4.2v11.6L15.5 10z" fill="currentColor" stroke="none" />,
  pause: <path d="M6 4v12M14 4v12" strokeWidth="3.2" />,
  check: <path d="m4 10.5 4 4 8-9" />,
  pen: <path d="M3.5 16.5 4.6 12 13.4 3.2l3.4 3.4L8 15.4zM11.4 5.2l3.4 3.4" />,
  copy: <path d="M7 7h9.5v9.5H7zM13 7V3.5H3.5V13H7" />,
  more: <path d="M4 10h.01M10 10h.01M16 10h.01" strokeWidth="3" />,
  trash: <path d="M3.5 5.5h13M8 5.5v-2h4v2M5.5 5.5l.8 11h7.4l.8-11" />,
  search: <path d="M13 13l4 4M8.5 14a5.5 5.5 0 1 1 0-11 5.5 5.5 0 0 1 0 11z" />,
  flag: <path d="M5 17.5v-14h10l-2.5 3.5L15 10.5H5" />,
  close: <path d="m5 5 10 10M15 5 5 15" />,
  plus: <path d="M10 4v12M4 10h12" />,
  hide: <path d="M3 10h14M6 6h8M6 14h8" />,
  big: <path d="M12 3.5h4.5V8M8 16.5H3.5V12M16.5 3.5 11.5 8.5M3.5 16.5l5-5" />,
  mic: <path d="M10 12.5a3 3 0 0 0 3-3v-4a3 3 0 0 0-6 0v4a3 3 0 0 0 3 3zM4.5 9.5a5.5 5.5 0 0 0 11 0M10 15v2.5" />,
  file: <path d="M10 13V4M6.5 7.5 10 4l3.5 3.5M3.5 13v3.5h13V13" />,
  down: <path d="m5 7.5 5 5 5-5" />,
  back: <path d="M16.5 10h-13M9 4.5 3.5 10 9 15.5" />,
  list: <path d="M3.5 5h13M3.5 10h13M3.5 15h8" />,
  ask: <path d="M3.5 4h13v9.5H9.5L6 16.8v-3.3H3.5z" />,
  folder: <path d="M3 15.5v-11h5l1.8 2.2H17v8.8z" />,
  form: <path d="M4.5 3h11v14h-11zM7.5 7h5M7.5 10h5M7.5 13h2.5" />,
  word: <path d="M4 4h12M10 4v12M7.5 16h5" />,
  tune: <path d="M3.5 6h6M13.5 6h3M3.5 14h3M10.5 14h6M11.5 4v4M8.5 12v4" />,
  person: <path d="M10 10a3.2 3.2 0 1 0 0-6.4A3.2 3.2 0 0 0 10 10zM3.8 17c.6-3 3-4.6 6.2-4.6s5.6 1.6 6.2 4.6" />,
  rail: <path d="M3 4h14v12H3zM8 4v12" />,
  back10: <path d="M4 6.5V3M4 6.5h3.5M4.3 6.3A7 7 0 1 1 3 10" />,
  next10: <path d="M16 6.5V3M16 6.5h-3.5M15.7 6.3A7 7 0 1 0 17 10" />,
  enter: <path d="M16 4.5V11H4.5M8 7.5 4.5 11 8 14.5" />,
  up: <path d="m5 12.5 5-5 5 5" />,
} as const;

export function Icon({ name, size = 20 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  );
}
