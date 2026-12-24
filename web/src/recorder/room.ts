const STEP = 800; // 50 ms
const KEPT = 600; // 30 seconds
const ENOUGH = 100; // 5 seconds
const MARGIN = 22; // dB between voices and the room, as in server/synopsis/audio.py
const HEARD = -50; // dB: below this nobody speaks
const RISES = 6; // dB: a voice rises at least this far over the room, a fan alone hardly rises and falls
const TALK = 1 / 6; // of the time kept: with less talk the voices can't be told
const ROARS = -28; // dB: a room that never gets quieter than this buries voices whether or not they can be told apart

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
      const talk = sorted.filter((db) => db > low + RISES).length;
      // What was told stays while nobody speaks, and it takes a clear change to take it back
      if (low > ROARS && high - low < MARGIN) this.noisy = true;
      else if (high > HEARD && talk > TALK * sorted.length) this.noisy = high - low < MARGIN + (this.noisy ? 3 : 0);
    }
    return this.noisy;
  }
}
