import { useState } from "react";
import Landing from "./components/Landing";
import SidePanel from "./components/SidePanel";
import Conversation from "./components/Conversation";
import CallSupport from "./components/CallSupport";
import Dashboard from "./components/Dashboard";

const PANEL_TITLE = { messageus: "Message Us", call: "Call Support" };

export default function App() {
  const [view, setView] = useState("landing"); // 'landing' | 'dashboard'
  const [panel, setPanel] = useState(null); // null | 'messageus' | 'call'

  function selectService(key) {
    if (key === "dashboard") {
      setPanel(null);
      setView("dashboard");
    } else {
      setPanel(key);
    }
  }

  function goHome() {
    setPanel(null);
    setView("landing");
  }

  return (
    <div className="app">
      <header className="header">
        <h1 className="brand" onClick={goHome}>Voxturn</h1>
        {view === "dashboard" && (
          <button className="back-btn" onClick={goHome}>← Back</button>
        )}
      </header>

      <main className="main">
        {view === "dashboard" ? <Dashboard /> : <Landing onSelect={selectService} />}
      </main>

      <SidePanel
        open={panel !== null}
        title={panel ? PANEL_TITLE[panel] : ""}
        onClose={() => setPanel(null)}
      >
        {panel === "messageus" && <Conversation />}
        {panel === "call" && <CallSupport />}
      </SidePanel>
    </div>
  );
}
