/* Sends the microphone sound as 20 ms frames of 16-bit samples. The context has a rate of 16 kHz. */
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Int16Array(320);
    this.filled = 0;
  }

  process([input]) {
    for (const sample of input[0] ?? new Float32Array(128)) {
      this.frame[this.filled++] = Math.max(-1, Math.min(1, sample)) * 32767;
      if (this.filled === this.frame.length) {
        this.port.postMessage(this.frame.slice().buffer);
        this.filled = 0;
      }
    }
    return true;
  }
}
registerProcessor("capture", Capture);
