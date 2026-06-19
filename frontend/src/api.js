// Thin API client for the Voxturn backend.
const BASE = import.meta.env.VITE_API_BASE || "";

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    throw new Error(`${options.method || "GET"} ${path} failed: ${res.status}`);
  }
  return res.json();
}

export function sendChat(message, sessionId) {
  return request("/chat", {
    method: "POST",
    body: JSON.stringify({ message, session_id: sessionId }),
  });
}

export function getDashboard() {
  return request("/api/dashboard");
}

export function getConversations(limit = 50) {
  return request(`/api/conversations?limit=${limit}`);
}

// Ship a client-side log line to the backend (written to the frontend log file).
export function postLog(level, message, context) {
  return fetch(`${BASE}/api/log`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ level, message, context }),
  }).catch(() => {}); // never let logging break the UI
}
