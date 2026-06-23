// Gapless PCM16 playback queue for the live voice client (Phase 4).
//
// The server streams raw PCM16 frames at the rate announced by `tts_begin`.
// Each frame is converted to a Float32 AudioBuffer and scheduled back-to-back
// using a running cursor so playback is seamless. flush() stops everything
// immediately (used on barge-in / cancel).

export class AudioPlayback {
  constructor() {
    this._ctx = null;
    this._sampleRate = 22050;
    this._nextTime = 0;
    this._sources = new Set();
  }

  begin(sampleRate) {
    this._sampleRate = sampleRate || 22050;
    if (!this._ctx || this._ctx.sampleRate !== this._sampleRate) {
      this._ctx?.close();
      this._ctx = new AudioContext({ sampleRate: this._sampleRate });
    }
    this._ctx.resume?.();
    this._nextTime = 0;
  }

  enqueue(arrayBuffer) {
    if (!this._ctx) this.begin(this._sampleRate);
    const pcm = new Int16Array(arrayBuffer);
    if (pcm.length === 0) return;

    const buffer = this._ctx.createBuffer(1, pcm.length, this._sampleRate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) channel[i] = pcm[i] / 32768;

    const src = this._ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(this._ctx.destination);

    const now = this._ctx.currentTime;
    const startAt = Math.max(now, this._nextTime);
    src.start(startAt);
    this._nextTime = startAt + buffer.duration;

    this._sources.add(src);
    src.onended = () => this._sources.delete(src);
  }

  // Stop all scheduled audio immediately (barge-in / cancel).
  flush() {
    for (const src of this._sources) {
      try {
        src.stop();
      } catch {
        /* already stopped */
      }
    }
    this._sources.clear();
    this._nextTime = this._ctx ? this._ctx.currentTime : 0;
  }

  async close() {
    this.flush();
    try {
      await this._ctx?.close();
    } catch {
      /* ignore */
    }
    this._ctx = null;
  }
}
