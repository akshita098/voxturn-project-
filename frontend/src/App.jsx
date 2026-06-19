import { useState } from "react";
import Chat from "./components/Chat";
import Dashboard from "./components/Dashboard";

export default function App() {
  const [tab, setTab] = useState("chat");

  return (
    <div className="app">
      <header className="header">
        <h1>Voxturn</h1>
        <nav className="tabs">
          <button
            className={tab === "chat" ? "tab active" : "tab"}
            onClick={() => setTab("chat")}
          >
            Chat
          </button>
          <button
            className={tab === "dashboard" ? "tab active" : "tab"}
            onClick={() => setTab("dashboard")}
          >
            Dashboard
          </button>
        </nav>
      </header>
      <main className="main">
        {tab === "chat" ? <Chat /> : <Dashboard />}
      </main>
    </div>
  );
}
