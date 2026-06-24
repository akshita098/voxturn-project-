// Mic capture for the live voice client (Phase 4).
//
// Opens the mic at 16 kHz mono with echo cancellation (critical so the agent's
// own playback doesn't bleed back into the mic and self-trigger barge-in), runs
// it through the pcm-worklet, and invokes onFrame(ArrayBuffer) with PCM16 frames.

export const CAPTURE_SAMPLE_RATE = 16000;

export class AudioCapture {
  constructor(onFrame) {
    this.onFrame = onFrame;
    this._ctx = null;
    this._stream = null;
    this._node = null;
    this._source = null;
  }

  async start() {
    this._stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        sampleRate: CAPTURE_SAMPLE_RATE,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });

    // Creating the context at 16 kHz makes the worklet receive 16 kHz audio
    // directly (the browser resamples the mic stream into the context).
    this._ctx = new AudioContext({ sampleRate: CAPTURE_SAMPLE_RATE });
    await this._ctx.audioWorklet.addModule("/pcm-worklet.js");

    this._source = this._ctx.createMediaStreamSource(this._stream);
    this._node = new AudioWorkletNode(this._ctx, "pcm-worklet");
    this._node.port.onmessage = (e) => {
      if (this.onFrame) this.onFrame(e.data); // ArrayBuffer of PCM16
    };
    this._source.connect(this._node);
    // Do NOT connect to destination — we don't want to hear our own mic.
  }

  async stop() {
    try {
      this._node?.disconnect();
      this._source?.disconnect();
      this._stream?.getTracks().forEach((t) => t.stop());
      await this._ctx?.close();
    } catch {
      /* ignore teardown errors */
    }
    this._ctx = this._stream = this._node = this._source = null;
  }
}
