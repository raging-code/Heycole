"""Serve the built dashboard page (Part 12A). Plain files, no login: the page itself holds no data.

    npm run build   (in pc/app/dashboard_frontend)   writes dist/
    python -m app.dashboard_backend                  serves dist/ at  /  and the API at  /api/...

Everything private is behind /api and needs the login token. This module only hands out the page's own files:
    /                   index.html
    /assets/...         the built JavaScript and CSS (cached for a year: the file names change when the code does)
    /anything-else      index.html again, so a refresh on #voice or a bookmark still opens the app
    /api/...            never answered here: an unknown API path is a plain 404
Nothing outside dist/ can be reached (no "..", no backslashes, no hidden files), and a missing build gives a short
page that says how to build it.
"""
from pathlib import Path
from typing import Optional

FRONTEND_ROOT = Path(__file__).resolve().parents[1] / "dashboard_frontend"
DEFAULT_DIST = FRONTEND_ROOT / "dist"

# 'self' covers the same-origin WebSocket too. Inline style attributes are used by the page, scripts are not inline.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
MISSING_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Cole</title>
<body style="font:16px/1.5 system-ui,sans-serif;max-width:34rem;margin:15vh auto;padding:0 1rem">
<h1>The dashboard page is not built yet</h1>
<p>The server is running. Build the page once, then reload:</p>
<pre>cd pc/app/dashboard_frontend
npm install
npm run build</pre>
<p>The API at /api works without it.</p></body></html>"""


def safe_file(root: Path, url_path: str) -> Optional[Path]:
    """The file under `root` for this URL path, or None. Never returns anything outside `root`."""
    if not url_path or "\\" in url_path or "\x00" in url_path:
        return None
    parts = [p for p in url_path.split("/") if p]
    if not parts or any(p.startswith(".") for p in parts):      # hidden files and ".." are never served
        return None
    try:
        base = root.resolve()
        target = (base.joinpath(*parts)).resolve()
        if base != target and base not in target.parents:       # a symlink or odd path leading outside
            return None
        return target if target.is_file() else None
    except (OSError, ValueError):
        return None


# The API documentation pages stay switched off (app.py): these are 404, never the app page.
RESERVED = frozenset({"docs", "redoc", "openapi.json"})


def is_reserved(url_path: str) -> bool:
    first = url_path.split("/", 1)[0]
    return url_path == "api" or url_path.startswith("api/") or first in RESERVED


def cache_header(url_path: str) -> str:
    return "public, max-age=31536000, immutable" if url_path.startswith("assets/") else "no-cache"


def register_static(app, dist=None) -> None:
    from fastapi import HTTPException
    from fastapi.responses import FileResponse, HTMLResponse

    root = Path(dist) if dist else DEFAULT_DIST

    @app.get("/{full_path:path}", include_in_schema=False)
    def page(full_path: str):
        if is_reserved(full_path):
            raise HTTPException(404, "not found")
        index = root / "index.html"
        if not index.is_file():
            return HTMLResponse(MISSING_PAGE, status_code=503, headers={**SECURITY_HEADERS, "Cache-Control": "no-store"})
        target = safe_file(root, full_path)
        if target is not None:
            return FileResponse(target, headers={**SECURITY_HEADERS, "Cache-Control": cache_header(full_path)})
        if Path(full_path).suffix:                                # a missing .js/.css/.png is a 404, not the app page
            raise HTTPException(404, "not found")
        return FileResponse(index, headers={**SECURITY_HEADERS, "Cache-Control": "no-cache"})
