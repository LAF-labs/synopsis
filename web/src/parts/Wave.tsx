import { type Ref, useEffect, useImperativeHandle, useRef } from "react";

const SLICE = 800; // samples of 16 kHz in one bar: 20 bars a second
const BAR = 3;
const PITCH = 6;

export interface WaveHandle {
  add: (samples: Int16Array) => void;
  mark: () => void;
}

/** The last seconds of sound, so that everybody at the table can see that they are being heard. */
export function Wave({ on, ref }: { on: boolean; ref?: Ref<WaveHandle> }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const bars = useRef<{ level: number; marked: boolean }[]>([]);
  const waiting = useRef(0); // bars that arrived together and still have to slide in
  useImperativeHandle(ref, () => ({
    add(samples) {
      for (let from = 0; from + SLICE <= samples.length; from += SLICE) {
        let peak = 0;
        for (let i = from; i < from + SLICE; i++) peak = Math.max(peak, Math.abs(samples[i] ?? 0));
        bars.current.push({ level: Math.sqrt(peak / 32768), marked: false }); // quiet voices have to show as well
        waiting.current++;
      }
      if (bars.current.length > 2000) bars.current.splice(0, 1000);
    },
    mark() {
      const last = bars.current.at(-1);
      if (last) last.marked = true;
    },
  }));

  useEffect(() => {
    const box = canvas.current;
    const pen = box?.getContext("2d");
    if (!box || !pen) return;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let frame = 0;
    let before = performance.now();
    const draw = (now: number) => {
      const passed = now - before;
      before = now;
      // A little faster than the sound comes in, so that it never falls behind.
      waiting.current = still || waiting.current > 12 ? 0 : Math.max(0, waiting.current - (passed / 1000) * 21);
      const scale = devicePixelRatio;
      const { clientWidth: width, clientHeight: height } = box;
      if (box.width !== Math.round(width * scale) || box.height !== Math.round(height * scale)) {
        box.width = Math.round(width * scale);
        box.height = Math.round(height * scale);
      }
      const css = getComputedStyle(box);
      const colour = css.color;
      const highlight = css.getPropertyValue("--mark");
      pen.setTransform(scale, 0, 0, scale, 0, 0);
      pen.clearRect(0, 0, width, height);
      const all = bars.current;
      for (let i = all.length - 1, x = width - BAR + waiting.current * PITCH; i >= 0 && x > -PITCH; i--, x -= PITCH) {
        const { level, marked } = all[i]!;
        if (marked) {
          pen.fillStyle = highlight;
          pen.fillRect(x - 3, 0, BAR + 6, height);
        }
        const tall = Math.max(BAR, level * height);
        pen.fillStyle = colour;
        pen.fillRect(x, (height - tall) / 2, BAR, tall);
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, []);
  return <canvas ref={canvas} className="wave" data-on={on || undefined} aria-hidden="true" />;
}
