"""Run the dashboard server:   python -m app.dashboard_backend"""
from __future__ import annotations

import sys


def main() -> int:
    try:
        import uvicorn
    except ImportError:
        print("uvicorn is not installed. Run:  pip install -r requirements.txt")
        return 1
    from .app import create_app
    from .settings import load_settings
    s = load_settings()
    try:
        from ..credentials import CredentialStore
        saved = CredentialStore().has_password()          # Part 7: a password saved from the dashboard wins
    except Exception:
        saved = False
    if saved:
        print("Using the admin password saved in the dashboard (change it on Voice & Security).")
    elif s.generated_password:
        print(f"No HEYCOLE_DASHBOARD_PASSWORD set. Temporary password for this run: {s.generated_password}")
    print(f"Dashboard on http://{s.host}:{s.port}")
    from .static import DEFAULT_DIST
    if not (DEFAULT_DIST / "index.html").is_file():
        print("The dashboard page is not built yet: cd app/dashboard_frontend, then  npm install  and  npm run build")
    try:     # Part 23: load the speaker model now, so the first Enrol / Test click does not wait for it
        from ..startup import preload_speaker_model
        preload_speaker_model()
    except Exception:
        pass
    uvicorn.run(create_app(s), host=s.host, port=s.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
