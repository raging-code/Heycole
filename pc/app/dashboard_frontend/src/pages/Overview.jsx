import { useEffect } from "react";
import Bot from "../components/Bot.jsx";
import HoldToTalk from "../components/HoldToTalk.jsx";
import { faceFor, FACES, hintFor } from "../botState.js";
import { describe, LINK_TEXT, timeAgo } from "../format.js";
import { useFetch, useOnline } from "../hooks.js";

const CONNECTION = {
  live: "Live",
  connecting: "Connecting",
  down: "Lost, reconnecting",
  full: "Too many dashboards open",
};

const CHECK_TEXT = {
  command: "Owner recognised",
  no_speech: "Owner recognised",
  rejected: "Voice not recognised",
  locked: "Locked",
  retry: "Too short or quiet",
  not_enrolled: "Voice not recognised", // Part 24
};

function Row({ label, children }) {
  return (
    <div className="row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Leds({ pi }) {
  if (!pi || !pi.leds) return <span className="muted">No reading</span>;
  const tasks = new Set(pi.tasks || []);
  return (
    <span className="hw">
      {["led_1", "led_2", "led_3"].map((id, i) => {
        const blinking = tasks.has(id) || tasks.has("all_leds");
        const cls = blinking ? "led blinking" : pi.leds[id] ? "led on" : "led";
        return (
          <span key={id} className="hw-item">
            <i className={cls} aria-hidden="true" />
            LED {i + 1} {blinking ? "blinking" : pi.leds[id] ? "on" : "off"}
          </span>
        );
      })}
      <span className="hw-item">
        <i className={"led" + (pi.buzzer_active ? " on" : "")} aria-hidden="true" />
        Buzzer {pi.buzzer_active ? "sounding" : "quiet"}
      </span>
    </span>
  );
}

function piText(hw) {
  if (!hw) return "Checking";
  if (hw.configured === false) return "Not set up";
  if (hw.link_state) return LINK_TEXT[hw.link_state] || hw.link_state;
  return hw.error || hw.message || "No answer";
}

export default function Overview({ live, hw, now, onAuthLost }) {
  const online = useOnline();
  const lastVoiceEvent = live.events.find((e) => e.type === "voice");
  const voice = useFetch("/api/verification", lastVoiceEvent ? lastVoiceEvent.id : 0, onAuthLost);
  useEffect(() => {
    document.title = "Cole";
  }, []);

  const link = hw ? hw.link_state : null;
  const face = faceFor(live.bot, link, now);
  const v = voice.data;
  const lv = live.bot.lastVerified;
  const lines = live.events
    .map((e) => ({ e, text: describe(e) }))
    .filter((x) => x.text)
    .slice(0, 8);

  return (
    <main className="overview">
      <section className="stage" aria-live="polite">
        <Bot face={face} />
        <h1>{FACES[face].label}</h1>
        <p className="hint">{hintFor(face, link)}</p>
        {live.bot.lastHeard && live.bot.lastHeard.text && (
          <p className="heard">
            “{live.bot.lastHeard.text}” <span className="muted">{timeAgo(live.bot.lastHeard.ts, now)}</span>
          </p>
        )}
        <HoldToTalk onAuthLost={onAuthLost} />
      </section>

      <section className="status">
        <h2>Status</h2>
        <dl>
          <Row label="Owner voice">
            {!v ? (
              <span className="muted">{voice.error || "Checking"}</span>
            ) : !v.configured ? (
              "Settings can't be read"
            ) : v.enrolled ? (
              `Enrolled, ${v.samples} samples`
            ) : (
              "Not enrolled"
            )}
            {v && v.configured && !v.model_downloaded && <span className="warn"> Speaker model missing</span>}
          </Row>
          <Row label="Last voice check">
            {lv ? (
              <>
                {CHECK_TEXT[lv.outcome] || "Checked"} <span className="muted">{timeAgo(lv.ts, now)}</span>
              </>
            ) : (
              <span className="muted">None yet</span>
            )}
          </Row>
          <Row label="Raspberry Pi">
            <span className={link === "PI_UNREACHABLE" || link === "PI_FAULT" ? "warn" : ""}>{piText(hw)}</span>
          </Row>
          <Row label="Hardware">
            <Leds pi={hw && hw.pi_state} />
          </Row>
          <Row label="This dashboard">{CONNECTION[live.status] || live.status}</Row>
          <Row label="Internet (this browser)">{online ? "Online" : "Offline"}</Row>
        </dl>
      </section>

      <section className="recent">
        <h2>Recent</h2>
        {lines.length === 0 ? (
          <p className="muted">Nothing yet. Say “Hey Cole” to start.</p>
        ) : (
          <ul>
            {lines.map(({ e, text }) => (
              <li key={e.id} className={e.type === "error" ? "is-error" : ""}>
                <span className="when">{timeAgo(e.ts, now)}</span>
                <span>{text}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}
