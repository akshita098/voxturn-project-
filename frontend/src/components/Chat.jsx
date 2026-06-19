import { useState, useRef, useEffect } from "react";
import { sendChat } from "../api";
import { logger } from "../logger";

// A stable per-tab session id so the backend can keep multi-turn memory.
function newSessionId() {
  return `web-${Math.random().toString(36).slice(2)}-${Date.now()}`;
}

export default function Chat() {
  const [sessionId] = useState(newSessionId);
  const [messages, setMessages] = useState([
    { role: "assistant", text: "Hi! Ask me about your order, e.g. \"ORD50001 ka status batao\"." },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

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

  return (
    <div className="chat">
      <div className="messages">
        {messages.map((m, i) => (
          <div key={i} className={`bubble ${m.role}`}>
            <div className="text">{m.text}</div>
            {m.meta && (
              <div className="meta">
                {m.meta.intent} · <span className={`mode ${m.meta.mode}`}>{m.meta.mode}</span>
              </div>
            )}
          </div>
        ))}
        {busy && <div className="bubble assistant"><div className="text typing">…</div></div>}
        <div ref={endRef} />
      </div>
      <form className="composer" onSubmit={submit}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Type a message…"
          disabled={busy}
        />
        <button type="submit" disabled={busy || !input.trim()}>Send</button>
      </form>
    </div>
  );
}
