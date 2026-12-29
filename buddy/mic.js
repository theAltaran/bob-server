// Runs in the browser's sound thread: hands over the microphone as 80 ms pieces of 16-bit samples.
registerProcessor("mic", class extends AudioWorkletProcessor {
  constructor() { super(); this.piece = new Int16Array(1280); this.n = 0; }
  process([[input]]) {
    if (input) for (const x of input) {
      this.piece[this.n++] = Math.max(-1, Math.min(1, x)) * 32767;
      if (this.n === 1280) { this.port.postMessage(this.piece.buffer, [this.piece.buffer]); this.piece = new Int16Array(1280); this.n = 0; }
    }
    return true;
  }
});
