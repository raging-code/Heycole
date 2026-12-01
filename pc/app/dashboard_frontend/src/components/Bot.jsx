import { FACES } from "../botState.js";

// The mini-bot (plan Section 9.1). One SVG; each face swaps its eyes, brows and mouth, and the CSS in
// styles.css animates them. Colours come from the --f variable that styles.css sets per face.
// Screen centre is (120, 115). Everything is drawn inside a group shifted 10px right so the "ears" fit.

function Eyes({ face }) {
  switch (face) {
    case "verified":
      return (
        <g className="f-line">
          <path d="M78 112 q14 -18 28 0" />
          <path d="M134 112 q14 -18 28 0" />
        </g>
      );
    case "locked":
      return (
        <g className="f-line">
          <path d="M78 108 h28" />
          <path d="M134 108 h28" />
        </g>
      );
    case "pi_unreachable":
      return (
        <g className="f-line glitch">
          <path d="M80 94 l22 22 M102 94 l-22 22" />
          <path d="M138 94 l22 22 M160 94 l-22 22" />
        </g>
      );
    case "processing":
      return (
        <g className="f-fill look">
          <circle cx="92" cy="106" r="9" />
          <circle cx="148" cy="106" r="9" />
        </g>
      );
    case "listening":
      return (
        <g className="f-fill">
          <ellipse cx="92" cy="104" rx="14" ry="18" />
          <ellipse cx="148" cy="104" rx="14" ry="18" />
        </g>
      );
    default:
      return (
        <g className={"f-fill" + (face === "idle" || face === "speaking" ? " blink" : "")}>
          <rect x="82" y="92" width="20" height="28" rx="10" />
          <rect x="138" y="92" width="20" height="28" rx="10" />
        </g>
      );
  }
}

function Mouth({ face }) {
  switch (face) {
    case "listening":
      return <ellipse className="f-line" cx="120" cy="146" rx="7" ry="8" />;
    case "processing":
      return (
        <>
          <path className="f-line" d="M106 142 h28" />
          <g className="f-fill dots">
            <circle cx="106" cy="162" r="3.5" />
            <circle cx="120" cy="162" r="3.5" />
            <circle cx="134" cy="162" r="3.5" />
          </g>
        </>
      );
    case "speaking":
      return <ellipse className="f-fill talk" cx="120" cy="146" rx="15" ry="9" />;
    case "verified":
      return <path className="f-line" d="M98 140 q22 22 44 0" />;
    case "unknown":
      return <path className="f-line" d="M100 148 q10 -9 20 0 t20 0" />;
    case "locked":
      return (
        <g>
          <path className="f-line thin" d="M113 142 v-6 a7 7 0 0 1 14 0 v6" />
          <rect className="f-fill" x="108" y="142" width="24" height="18" rx="4" />
        </g>
      );
    case "pi_unreachable":
      return <path className="f-line" d="M98 150 l11 -10 l11 10 l11 -10 l11 10" />;
    default:
      return <path className="f-line" d="M104 144 q16 10 32 0" />;
  }
}

function Extras({ face }) {
  switch (face) {
    case "unknown":
      return (
        <>
          <path className="f-line thin" d="M76 82 l28 8 M164 82 l-28 8" />
          <text className="f-fill badge" x="178" y="84" textAnchor="middle">?</text>
        </>
      );
    case "verified":
      return <path className="f-line thin" d="M168 74 l7 7 l13 -14" />;
    case "pi_unreachable":
      return (
        <g className="f-fill scan">
          <rect x="44" y="86" width="152" height="4" rx="2" />
          <rect x="44" y="124" width="152" height="4" rx="2" />
          <rect x="44" y="152" width="152" height="4" rx="2" />
        </g>
      );
    default:
      return null;
  }
}

export default function Bot({ face }) {
  const meta = FACES[face] || FACES.idle;
  return (
    <svg className="bot" data-face={face} viewBox="0 0 260 226" role="img" aria-label={meta.label}>
      <g transform="translate(10 0)">
        <g className="waves f-line thin">
          <path className="w1" d="M2 98 q-10 18 0 36" />
          <path className="w2" d="M-8 90 q-18 26 0 52" />
          <path className="w1" d="M238 98 q10 18 0 36" />
          <path className="w2" d="M248 90 q18 26 0 52" />
        </g>
        <line className="antenna" x1="120" y1="32" x2="120" y2="14" />
        <circle className="antenna-dot" cx="120" cy="10" r="6" />
        <rect className="ear" x="6" y="98" width="16" height="40" rx="7" />
        <rect className="ear" x="218" y="98" width="16" height="40" rx="7" />
        <rect className="shell" x="18" y="30" width="204" height="176" rx="52" />
        <rect className="screen" x="40" y="52" width="160" height="132" rx="32" />
        <g className="face" key={face}>
          <Eyes face={face} />
          <Mouth face={face} />
          <Extras face={face} />
        </g>
      </g>
    </svg>
  );
}
