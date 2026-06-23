import { logger } from "../logger";

// "Call Support" launches the user's installed SIP softphone (Linphone/Zoiper)
// and dials extension 6000 on the FreeSWITCH IVR.
//
// IMPORTANT: the link host MUST equal the softphone account's SIP domain (the
// FreeSWITCH LAN IP, e.g. 172.16.1.86) and carry NO port. Only then does the
// softphone route the call THROUGH the registered account (user 1000) — which
// authenticates and lands in the "default" dialplan context where the IVR lives.
// Using "localhost" or an explicit :port makes the softphone place a direct,
// unregistered call that FreeSWITCH abandons. Set VITE_SIP_HOST in frontend/.env.
const SIP_HOST =
  import.meta.env.VITE_SIP_HOST || (typeof location !== "undefined" ? location.hostname : "localhost");
const SIP_PORT = import.meta.env.VITE_SIP_PORT || ""; // empty → match account domain
const SIP_URI =
  import.meta.env.VITE_SIP_URI || `sip:6000@${SIP_HOST}${SIP_PORT ? ":" + SIP_PORT : ""}`;

export default function CallSupport() {
  return (
    <div className="call-support">
      <p style={{ color: "var(--muted)", margin: 0 }}>
        Talk to our voice support line. Tap below to dial from your softphone.
      </p>

      <a
        className="call-now"
        href={SIP_URI}
        onClick={() => logger.info("call support clicked", { sip: SIP_URI })}
      >
        📞 Call now ({SIP_URI})
      </a>
    </div>
  );
}
