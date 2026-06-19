// Frontend logger. Mirrors to the browser console AND forwards to the backend
// `/api/log` endpoint, which writes a daily-rotating frontend log file separate
// from the backend's.
import { postLog } from "./api";

function emit(level, message, context) {
  const line = context ? `${message} ${JSON.stringify(context)}` : message;
  // eslint-disable-next-line no-console
  (console[level] || console.log)(`[voxturn] ${line}`);
  postLog(level, message, context);
}

export const logger = {
  info: (msg, ctx) => emit("info", msg, ctx),
  warn: (msg, ctx) => emit("warn", msg, ctx),
  error: (msg, ctx) => emit("error", msg, ctx),
};

// Capture uncaught errors so they reach the frontend log file too.
if (typeof window !== "undefined") {
  window.addEventListener("error", (e) =>
    logger.error("Uncaught error", { message: e.message, source: e.filename })
  );
  window.addEventListener("unhandledrejection", (e) =>
    logger.error("Unhandled promise rejection", { reason: String(e.reason) })
  );
}
