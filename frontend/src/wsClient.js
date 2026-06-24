// WebSocket client for the live voice endpoint (/ws/voice), Phase 4.
//
// Sends PCM16 binary frames + JSON control; dispatches server events to
// callbacks. Binary messages from the server are TTS PCM frames.

export class VoiceSocket {
  constructor(sessionId, handlers = {}) {
    this.sessionId = sessionId;
    this.handlers = handlers; // { onState, onTranscript, onToken, onTtsBegin, onAudio, onCancel, onTurnEnd, onError, onOpen, onClose }
    this.ws = null;
  }

  connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${location.host}/ws/voice?session_id=${encodeURIComponent(this.sessionId)}`;
    this.ws = new WebSocket(url);
    this.ws.binaryType = "arraybuffer";

    this.ws.onopen = () => {
      this.sendControl({ type: "start", session_id: this.sessionId });
      this.handlers.onOpen?.();
    };
    this.ws.onclose = () => this.handlers.onClose?.();
    this.ws.onerror = (e) => this.handlers.onError?.(e);
    this.ws.onmessage = (ev) => this._onMessage(ev);
  }

  _onMessage(ev) {
    if (ev.data instanceof ArrayBuffer) {
      this.handlers.onAudio?.(ev.data);
      return;
    }
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    switch (msg.type) {
      case "state":
        this.handlers.onState?.(msg.state);
        break;
      case "final_transcript":
        this.handlers.onTranscript?.(msg.text, msg.language);
        break;
      case "token":
        this.handlers.onToken?.(msg.text);
        break;
      case "tts_begin":
        this.handlers.onTtsBegin?.(msg.sample_rate);
        break;
      case "cancel":
        this.handlers.onCancel?.();
        break;
      case "turn_end":
        this.handlers.onTurnEnd?.();
        break;
      case "error":
        this.handlers.onError?.(msg.detail);
        break;
      default:
        break;
    }
  }

  sendAudio(arrayBuffer) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(arrayBuffer);
  }

  sendControl(obj) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(obj));
  }

  bargeIn() {
    this.sendControl({ type: "barge_in" });
  }

  close() {
    try {
      this.sendControl({ type: "stop" });
      this.ws?.close();
    } catch {
      /* ignore */
    }
    this.ws = null;
  }
}
