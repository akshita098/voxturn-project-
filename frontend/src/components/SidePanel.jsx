import { useEffect } from "react";

// Reusable left slide-in drawer with a dimmed overlay. `open` controls
// visibility; `onClose` fires on the overlay click, the × button, or Esc.
export default function SidePanel({ open, title, onClose, children }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <>
      <div className={`panel-overlay ${open ? "open" : ""}`} onClick={onClose} />
      <aside className={`side-panel ${open ? "open" : ""}`} role="dialog" aria-hidden={!open}>
        <div className="side-panel-header">
          <h3>{title}</h3>
          <button className="icon-btn" onClick={onClose} aria-label="Close">×</button>
        </div>
        <div className="side-panel-body">{open && children}</div>
      </aside>
    </>
  );
}
