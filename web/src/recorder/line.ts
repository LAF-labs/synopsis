import type { Passage, Utterance } from "../types";

export interface LineEvents {
  onState(state: "connecting" | "open" | "lost"): void;
  onSaid(utterance: Utterance): void;
  onVoice(speaking: boolean, waiting: number): void;
  onTranslated(lines: Record<number, string>): void;
  /** A new heading, or the last one with more under it. */
  onPassage(passage: Passage): void;
  onReady(captions: boolean): void;
  /** Recording cannot go on: signed out, opened elsewhere, or already finished. */
  onEnd(reason: string): void;
}

const BYTES_PER_MS = 32;
const PACKET = 32000 * 4;
const SILENCE = 8000; // the server confirms every second or so; this long without a word means the line is dead

/**
 * Carries the sound to the server. Every packet says where it starts, the server says how much it has,
 * and nothing is thrown away here before the server has it. A lost connection costs nothing.
 */
export class Line {
  private socket: WebSocket | null = null;
  private waiting: Uint8Array<ArrayBuffer>[] = []; // sound the server has not confirmed
  private base = 0; // where `waiting` starts
  private sent = 0; // how far has been sent on this connection
  private ready = false;
  private begun = false;
  private tries = 0;
  private closed = false;
  private timer = 0;
  private heard = 0;

  constructor(
    private readonly recordId: string,
    private readonly events: LineEvents,
  ) {
    this.connect();
  }

  /** Bytes recorded so far, on the server or not. */
  get total(): number {
    return this.base + this.waiting.reduce((n, p) => n + p.length, 0);
  }
  get unsaved(): number {
    return this.total - this.base;
  }
  get over(): boolean {
    return this.closed;
  }
  get ms(): number {
    return this.total / BYTES_PER_MS;
  }

  push(samples: Int16Array<ArrayBuffer>): void {
    if (!this.waiting.length) this.heard = Date.now(); // nothing was owed until now
    this.waiting.push(new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength));
    if (this.socket && Date.now() - this.heard > SILENCE) this.lost();
    this.flush();
  }

  private connect(): void {
    if (this.closed) return;
    this.events.onState("connecting");
    this.heard = Date.now();
    const url = `${location.origin.replace(/^http/, "ws")}/api/records/${this.recordId}/live`;
    const socket = new WebSocket(url);
    this.socket = socket;
    socket.onmessage = (e) => this.receive(JSON.parse(e.data));
    socket.onclose = (e) => {
      if (this.socket !== socket || this.closed) return;
      this.ready = false;
      const over: Record<number, string> = {
        4000: "다른 창에서 이 녹음을 이어받았습니다.",
        4401: "로그인이 끝났습니다. 다시 로그인하면 이어서 녹음할 수 있습니다.",
        4403: "이 주소에서는 녹음할 수 없습니다.",
        4409: "이미 끝난 녹음입니다.",
      };
      if (over[e.code]) {
        this.close();
        this.events.onEnd(over[e.code] as string);
        return;
      }
      this.lost();
    };
  }

  private lost(): void {
    const old = this.socket;
    this.socket = null; // a cable pulled out sends no goodbye, so do not wait for one
    old?.close();
    this.ready = false;
    this.events.onState("lost");
    clearTimeout(this.timer);
    this.timer = window.setTimeout(() => this.connect(), Math.min(8000, 500 * 2 ** this.tries++));
  }

  private receive(m: any): void {
    this.heard = Date.now();
    if (m.type === "ready") {
      if (!this.begun) this.base = m.bytes;
      this.begun = true;
      // A power cut can take back what the server had. Silence fills the gap, so that what follows keeps its time.
      while (this.base > m.bytes) {
        const gap = new Uint8Array(Math.min(PACKET, this.base - m.bytes));
        this.waiting.unshift(gap);
        this.base -= gap.length;
      }
      this.tries = 0;
      this.confirm(m.bytes);
      this.sent = Math.max(this.base, m.bytes);
      this.ready = true;
      this.events.onReady(m.captions);
      this.events.onState("open");
      this.flush();
    } else if (m.type === "saved") {
      this.confirm(m.bytes);
      this.flush();
    } else if (m.type === "said") {
      this.events.onSaid(m.utterance);
    } else if (m.type === "voice") {
      this.events.onVoice(m.on, m.waiting);
    } else if (m.type === "translated") {
      this.events.onTranslated(m.lines);
    } else if (m.type === "passage") {
      this.events.onPassage(m.passage);
    }
  }

  private confirm(bytes: number): void {
    while (this.waiting[0] && this.base + this.waiting[0].length <= bytes) {
      this.base += this.waiting[0].length;
      this.waiting.shift();
    }
  }

  private flush(): void {
    if (!this.ready || this.socket?.readyState !== WebSocket.OPEN || this.socket.bufferedAmount > PACKET * 8) return;
    let at = this.base;
    let start = -1;
    let parts: Uint8Array[] = [];
    let size = 0;
    const send = () => {
      if (!size) return;
      const packet = new Uint8Array(8 + size);
      new DataView(packet.buffer).setBigUint64(0, BigInt(start), true);
      let to = 8;
      for (const p of parts) {
        packet.set(p, to);
        to += p.length;
      }
      this.socket?.send(packet);
      this.sent = start + size;
      parts = [];
      size = 0;
      start = -1;
    };
    for (const p of this.waiting) {
      if (at >= this.sent) {
        if (start < 0) start = at;
        parts.push(p);
        size += p.length;
        if (size >= PACKET) send();
      }
      at += p.length;
    }
    send();
  }

  /** Resolves when the server has everything. */
  async drained(): Promise<void> {
    while (this.unsaved > 0 && !this.closed) await new Promise((r) => setTimeout(r, 100));
  }

  close(): void {
    this.closed = true;
    clearTimeout(this.timer);
    this.socket?.close();
  }
}
