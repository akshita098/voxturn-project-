import { useEffect, useState } from "react";
import { getConversations, getDashboard } from "../api";
import { logger } from "../logger";

export default function Dashboard() {
  const [summary, setSummary] = useState(null);
  const [logs, setLogs] = useState([]);
  const [error, setError] = useState(null);

  useEffect(() => {
    Promise.all([getDashboard(), getConversations(50)])
      .then(([s, c]) => {
        setSummary(s);
        setLogs(c.conversations || []);
      })
      .catch((err) => {
        logger.error("dashboard load failed", { error: String(err) });
        setError("Could not load dashboard data.");
      });
  }, []);

  if (error) return <div className="panel error">{error}</div>;
  if (!summary) return <div className="panel">Loading…</div>;

  return (
    <div className="dashboard">
      <div className="cards">
        <Stat label="Conversations" value={summary.total_conversations} />
        <Stat label="Orders" value={summary.total_orders} />
        <Stat
          label="Agent vs Rules"
          value={(summary.by_mode || []).map((m) => `${m.mode}:${m.count}`).join("  ")}
        />
      </div>

      <h3>Intents</h3>
      <div className="bars">
        {(summary.by_intent || []).map((row) => (
          <div className="bar-row" key={row.intent}>
            <span className="bar-label">{row.intent}</span>
            <span className="bar-count">{row.count}</span>
          </div>
        ))}
      </div>

      <h3>Recent conversations</h3>
      <table className="logs">
        <thead>
          <tr>
            <th>When</th><th>Message</th><th>Intent</th><th>Mode</th><th>Response</th>
          </tr>
        </thead>
        <tbody>
          {logs.map((row) => (
            <tr key={row.id}>
              <td className="nowrap">{row.created_at}</td>
              <td>{row.message}</td>
              <td>{row.intent}</td>
              <td><span className={`mode ${row.mode}`}>{row.mode}</span></td>
              <td>{row.response}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Stat({ label, value }) {
  return (
    <div className="card">
      <div className="card-value">{value}</div>
      <div className="card-label">{label}</div>
    </div>
  );
}
