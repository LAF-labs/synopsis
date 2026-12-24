// Runs on the audio thread: turns the microphone into 16 kHz 16-bit samples, a quarter second at a time.
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / 16000;
    this.at = 0; // position of the next output sample inside the coming input
    this.sum = 0;
    this.count = 0;
    this.out = new Int16Array(4000);
    this.filled = 0;
    this.peak = 0;
    this.on = true;
    this.port.onmessage = (e) => {
      if (e.data === "pause") this.on = false;
      if (e.data === "resume") this.on = true;
      if (e.data === "flush") {
        this.send();
        this.port.postMessage("flushed");
      }
    };
  }
  send() {
    if (!this.filled) return;
    const part = this.out.slice(0, this.filled);
    this.port.postMessage({ samples: part, peak: this.peak }, [part.buffer]);
    this.filled = 0;
    this.peak = 0;
  }
  process(inputs) {
    const input = inputs[0];
    if (!this.on || !input || !input.length) return true;
    const frames = input[0].length;
    for (let i = 0; i < frames; i++) {
      let x = 0;
      for (const channel of input) x += channel[i];
      // Averaging everything that falls into one output sample is a simple low-pass filter.
      this.sum += x / input.length;
      this.count++;
      this.at++;
      if (this.at >= this.step) {
        this.at -= this.step;
        const value = Math.max(-1, Math.min(1, this.sum / this.count));
        this.sum = 0;
        this.count = 0;
        this.peak = Math.max(this.peak, Math.abs(value));
        this.out[this.filled++] = value * 32767;
        if (this.filled === this.out.length) this.send();
      }
    }
    return true;
  }
}
registerProcessor("capture", Capture);
