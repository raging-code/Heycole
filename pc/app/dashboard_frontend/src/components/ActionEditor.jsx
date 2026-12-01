import { actionWord, deviceName, MAX_ROWS, newRow, withDevice } from "../commandsLogic.js";

/** Rows of "device + action". `allowed` is { device: [actions] }. */
export default function ActionEditor({ rows, onChange, allowed, disabled }) {
  const set = (i, row) => onChange(rows.map((r, k) => (k === i ? row : r)));
  return (
    <div className="actions-edit">
      {rows.map((r, i) => (
        <div className="arow" key={i}>
          <select aria-label={`Device ${i + 1}`} value={r.device} disabled={disabled} onChange={(e) => set(i, withDevice(r, e.target.value, allowed))}>
            {Object.keys(allowed).map((d) => (
              <option key={d} value={d}>{deviceName(d)}</option>
            ))}
          </select>
          <select aria-label={`Action ${i + 1}`} value={r.action} disabled={disabled} onChange={(e) => set(i, { ...r, action: e.target.value })}>
            {(allowed[r.device] || []).map((a) => (
              <option key={a} value={a}>{actionWord(a)}</option>
            ))}
          </select>
          <button type="button" className="btn ghost small" disabled={disabled || rows.length < 2} onClick={() => onChange(rows.filter((_, k) => k !== i))}
            aria-label={`Remove action ${i + 1}`}>
            Remove
          </button>
        </div>
      ))}
      <button type="button" className="btn ghost small" disabled={disabled || rows.length >= MAX_ROWS} onClick={() => onChange([...rows, newRow(allowed)])}>
        Add another action
      </button>
    </div>
  );
}
