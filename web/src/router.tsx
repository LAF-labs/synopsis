import { type AnchorHTMLAttributes, type MouseEvent, useEffect, useState } from "react";

export const MOVED = "synopsis:moved";
history.scrollRestoration = "manual"; // the browser would do it before the page is drawn

/** Going back returns to the place in the list, not to its top. */
addEventListener("popstate", () => {
  const { y = 0 } = history.state ?? {};
  requestAnimationFrame(() => requestAnimationFrame(() => window.scrollTo(0, y)));
});

export function go(path: string, replace = false): void {
  if (!replace) history.replaceState({ y: window.scrollY }, "");
  history[replace ? "replaceState" : "pushState"](null, "", path);
  window.dispatchEvent(new Event(MOVED));
  window.scrollTo(0, 0);
}

export function usePath(): string {
  const [path, set] = useState(location.pathname);
  useEffect(() => {
    const update = () => set(location.pathname);
    window.addEventListener("popstate", update);
    window.addEventListener(MOVED, update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener(MOVED, update);
    };
  }, []);
  return path;
}

export function Link({ href = "/", onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const follow = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    go(href);
  };
  return <a href={href} onClick={follow} {...rest} />;
}
