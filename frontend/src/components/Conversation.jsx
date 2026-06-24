import { useEffect, useRef, useState } from "react";
import { sendChat } from "../api";
import { logger } from "../logger";
import { AudioCapture } from "../audioCapture";
import { AudioPlayback } from "../audioPlayback";
import { VoiceSocket } from "../wsClient";

// One conversation surface for both text and voice. Text is the default mode
// (POST /chat); "Start talking" layers the Phase 4 live-voice pipeline
// (/ws/voice) on top of the SAME transcript and session id, so context carries
// across both modes.
function newSessionId() {
  return `web-${Math.random().toString(36).slice(2)}-${Date.now()}`;
}

const STATE_LABEL = {
  LISTENING: "Listening…",
  TRANSCRIBING: "Transcribing…",
  THINKING: "Thinking…",
  SPEAKING: "Speaking…",
  INTERRUPTED: "Interrupted",
};

export default function Conversation() {
  const [sessionId] = useState(newSessionId);
  const [messages, setMessages] = useState([
    { role: "assistant", text: 'Hi! Ask me about your order, e.g. "ORD50001 ka status batao" — type below or tap Start talking.' },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  // Voice mode
  const [live, setLive] = useState(false);
  const [voiceState, setVoiceState] = useState("idle");
  const [voiceError, setVoiceError] = useState(null);
  const socketRef = useRef(null);
  const captureRef = useRef(null);
  const playbackRef = useRef(null);
  const replyRef = useRef("");
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy, voiceState]);

  useEffect(() => () => stopVoice(), []); // cleanup on unmount

  // ── Text mode ──────────────────────────────────────────────────────────
  async function submit(e) {
    e.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    setMessages((m) => [...m, { role: "user", text }]);
    setBusy(true);
    try {
      const res = await sendChat(text, sessionId);
      logger.info("chat reply", { intent: res.intent, mode: res.mode });
      setMessages((m) => [
        ...m,
        { role: "assistant", text: res.response, meta: { intent: res.intent, mode: res.mode } },
      ]);
    } catch (err) {
      logger.error("chat request failed", { error: String(err) });
      setMessages((m) => [
        ...m,
        { role: "assistant", text: "Sorry, something went wrong reaching the server.", error: true },
      ]);
    } finally {
      setBusy(false);
    }
  }

  // ── Voice mode ─────────────────────────────────────────────────────────
  async function startVoice() {
    setVoiceError(null);
    const playback = new AudioPlayback();
    const socket = new VoiceSocket(sessionId, {
      onState: (s) => setVoiceState(s),
      onTranscript: (text) => {
        replyRef.current = "";
        setMessages((m) => [...m, { role: "user", text }]);
      },
      onToken: (tok) => {
        replyRef.current = (replyRef.current ? replyRef.current + " " : "") + tok;
        setMessages((m) => upsertAssistant(m, replyRef.current));
      },
      onTtsBegin: (sr) => playback.begin(sr),
      onAudio: (buf) => playback.enqueue(buf),
      onCancel: () => {
        playback.flush(); // barge-in: stop the agent's audio immediately
        replyRef.current = "";
      },
      onTurnEnd: () => {
        replyRef.current = "";
      },
      onError: (e) => {
        logger.error("voice ws error", { error: String(e) });
        setVoiceError("Voice connection error. Is the backend running?");
      },
      onClose: () => setVoiceState("idle"),
    });
    const capture = new AudioCapture((frame) => socket.sendAudio(frame));
    try {
      socket.connect();
      await capture.start();
      socketRef.current = socket;
      captureRef.current = capture;
      playbackRef.current = playback;
      setLive(true);
      logger.info("voice started", { session: sessionId });
    } catch (err) {
      logger.error("voice start failed", { error: String(err) });
      setVoiceError("Microphone access failed. Grant mic permission and retry.");
      await capture.stop();
      socket.close();
    }
  }

  async function stopVoice() {
    await captureRef.current?.stop();
    await playbackRef.current?.close();
    socketRef.current?.close();
    captureRef.current = playbackRef.current = socketRef.current = null;
    setLive(false);
    setVoiceState("idle");
  }

  return (
    <div className="chat">
      <div className="conv-toolbar">
        {!live ? (
          <button type="button" className="voice-btn" onClick={startVoice}>🎙 Start talking</button>
        ) : (
          <button type="button" className="voice-btn live" onClick={stopVoice}>■ Stop voice</button>
        )}
        {live && <span className="voice-badge">{STATE_LABEL[voiceState] || voiceState}</span>}
      </div>

      <div className="messages">
        {messages.map((m, i) => (
          <div key={i} className={`bubble ${m.role}`}>
            <div className="text" style={m.error ? { color: "#fca5a5" } : undefined}>{m.text}</div>
            {m.meta && (
              <div className="meta">
                {m.meta.intent} · <span className={`mode ${m.meta.mode}`}>{m.meta.mode}</span>
              </div>
            )}
          </div>
        ))}
        {busy && <div className="bubble assistant"><div className="text typing">…</div></div>}
        {voiceError && (
          <div className="bubble assistant"><div className="text" style={{ color: "#fca5a5" }}>{voiceError}</div></div>
        )}
        <div ref={endRef} />
      </div>

      <form className="composer" onSubmit={submit}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={live ? "Speak, or type a message…" : "Type a message…"}
          disabled={busy}
        />
        <button type="submit" disabled={busy || !input.trim()}>Send</button>
      </form>
    </div>
  );
}

function upsertAssistant(messages, text) {
  const last = messages[messages.length - 1];
  if (last && last.role === "assistant" && !last.meta) {
    return [...messages.slice(0, -1), { role: "assistant", text }];
  }
  return [...messages, { role: "assistant", text }];
}
