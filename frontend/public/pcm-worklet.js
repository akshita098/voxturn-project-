// AudioWorklet that converts mic audio to PCM16 frames for the live voice WS.
//
// The AudioContext is created at 16 kHz (see audioCapture.js), so the audio this
// processor receives is already at the rate the backend VAD/STT expect — no
// resampling needed here, just Float32 -> Int16 packing. We batch ~1024 samples
// (~64 ms) per message to keep WS traffic light.
class PCMWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this._buf = new Int16Array(1024);
    this._n = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;
    const channel = input[0]; // mono
    if (!channel) return true;

    for (let i = 0; i < channel.length; i++) {
      let s = channel[i];
      // Clamp and scale float [-1,1] -> int16.
      s = Math.max(-1, Math.min(1, s));
      this._buf[this._n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this._n === this._buf.length) {
        // Transfer a copy so the buffer can be reused immediately.
        const out = this._buf.slice(0);
        this.port.postMessage(out.buffer, [out.buffer]);
        this._n = 0;
      }
    }
    return true;
  }
}

registerProcessor("pcm-worklet", PCMWorklet);
