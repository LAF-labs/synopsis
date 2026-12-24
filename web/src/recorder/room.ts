const STEP = 800; // 50 ms
const KEPT = 600; // 30 seconds
const ENOUGH = 100; // 5 seconds
const MARGIN = 22; // dB between voices and the room, as in server/synopsis/audio.py
const HEARD = -40; // dB: below this nobody speaks
const RISES = 6; // dB: a fan alone hardly rises and falls, so nobody has spoken yet

/** Tells while people record whether voices hardly stand out from the noise around them. */
export class Room {
  noisy = false;
  private loud: number[] = [];

  hear(samples: Int16Array): boolean {
    for (let at = 0; at + STEP <= samples.length; at += STEP) {
      let sum = 0;
      for (let i = at; i < at + STEP; i++) sum += (samples[i] as number) ** 2;
      this.loud.push(20 * Math.log10(Math.max(1, Math.sqrt(sum / STEP)) / 32768));
    }
    this.loud = this.loud.slice(-KEPT);
    if (this.loud.length >= ENOUGH) {
      const sorted = [...this.loud].sort((a, b) => a - b);
      const [low, high] = [0.1, 0.95].map((p) => sorted[Math.floor(p * (sorted.length - 1))] as number) as [number, number];
      // What was told stays while nobody speaks, and it takes a clear change to take it back
      if (high > HEARD && high - low > RISES) this.noisy = high - low < MARGIN + (this.noisy ? 3 : 0);
    }
    return this.noisy;
  }
}
