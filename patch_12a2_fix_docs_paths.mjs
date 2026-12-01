#!/usr/bin/env node
/**
 * Hey Cole - Patch 12A2: /docs, /redoc and /openapi.json are 404 again (the page route had started answering /docs).
 * Usage (repo root):  node patch_12a2_fix_docs_paths.mjs [--dry-run]     Idempotent. Needs patch 12A.
 */
import fs from "node:fs";
import path from "node:path";
const DRY = process.argv.includes("--dry-run");
const ROOT = process.cwd();
const EDITS = {
  "pc/app/dashboard_backend/static.py": {
    marker: "RESERVED",
    pairs: [
      ['def cache_header(url_path: str) -> str:',
       '# The API documentation pages stay switched off (app.py): these are 404, never the app page.\nRESERVED = frozenset({"docs", "redoc", "openapi.json"})\n\n\ndef is_reserved(url_path: str) -> bool:\n    first = url_path.split("/", 1)[0]\n    return url_path == "api" or url_path.startswith("api/") or first in RESERVED\n\n\ndef cache_header(url_path: str) -> str:'],
      ['        if full_path == "api" or full_path.startswith("api/"):\n', '        if is_reserved(full_path):\n'],
    ],
  },
  "pc/tests/test_dashboard_static.py": {
    marker: "test_api_docs_paths_stay_off",
    pairs: [
      ["def test_missing_build_explains_itself(tmp_path):",
       'def test_api_docs_paths_stay_off(tmp_path, dist):\n    c = make(tmp_path, dist)\n    for path in ("/docs", "/docs/x", "/redoc", "/openapi.json"):\n        r = c.get(path)\n        assert r.status_code == 404 and "Cole app" not in r.text, path\n\n\ndef test_reserved_paths():\n    from app.dashboard_backend.static import is_reserved\n    assert all(is_reserved(p) for p in ("api", "api/x", "docs", "docs/oauth2-redirect", "redoc", "openapi.json"))\n    assert not any(is_reserved(p) for p in ("", "voice", "assets/a.js", "apis", "documents"))\n\n\ndef test_missing_build_explains_itself(tmp_path):'],
    ],
  },
};
const p = (...a) => path.join(ROOT, ...a);
const log = (t, m) => console.log("  " + t.padEnd(9) + " " + m);
if (!fs.existsSync(p("pc/app/dashboard_backend/static.py"))) { console.error("\nERROR: static.py not found. Apply patch 12A first, from the repo root."); process.exit(1); }
let warnings = 0;
console.log("Patch 12A2: keep /docs, /redoc, /openapi.json off" + (DRY ? "  [dry run]" : "") + "\n");
for (const [rel, e] of Object.entries(EDITS)) {
  const file = p(rel);
  const cur = fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "");
  if (cur.includes(e.marker)) { log("same", rel + " (already patched)"); continue; }
  const eol = cur.includes("\r\n") ? "\r\n" : "\n";
  const conv = (s) => s.replace(/\r\n/g, "\n").replace(/\n/g, eol);
  let next = cur, ok = true;
  for (const [from, to] of e.pairs) {
    if (!next.includes(conv(from))) { ok = false; break; }
    next = next.replace(conv(from), () => conv(to));
  }
  if (!ok) { warnings++; log("WARN", rel + ": expected text not found, nothing changed in this file"); continue; }
  log("update", rel);
  if (!DRY) fs.writeFileSync(file, next);
}
console.log("\nDone." + (DRY ? " (nothing written)" : "") + (warnings ? "  " + warnings + " warning(s) above: send them to me." : "") + "\n\nNext (PowerShell, from the repo root):\n  cd pc\n  pytest -q\n");
