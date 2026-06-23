// Landing page: Voxturn intro + service cards ("Get in touch" style).
const SERVICES = [
  {
    key: "messageus",
    icon: "💬",
    title: "Message Us",
    desc: "Chat or talk to our assistant about your order — type or use your voice.",
    cta: "Start a conversation",
  },
  {
    key: "call",
    icon: "📞",
    title: "Call Support",
    desc: "Speak to our voice support line from your phone or softphone.",
    cta: "Call now",
  },
  {
    key: "dashboard",
    icon: "📊",
    title: "Admin Dashboard",
    desc: "View call logs, intents, and conversation analytics.",
    cta: "Open dashboard",
  },
];

export default function Landing({ onSelect }) {
  return (
    <div className="landing">
      <div className="hero">
        <h2>Get in touch with Voxturn</h2>
        <p>
          Need to track an order or get help? Reach our AI customer-support agent
          by message, voice, or phone — whatever works for you.
        </p>
      </div>
      <div className="services">
        {SERVICES.map((s) => (
          <div key={s.key} className="service-card" onClick={() => onSelect(s.key)}>
            <div className="service-icon">{s.icon}</div>
            <div className="service-title">{s.title}</div>
            <div className="service-desc">{s.desc}</div>
            <div className="service-cta">{s.cta}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
