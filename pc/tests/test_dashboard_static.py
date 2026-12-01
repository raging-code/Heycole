"""Part 12A: serving the built dashboard page.

The first group needs only plain Python. The second group needs FastAPI + httpx (skipped if they are missing).
"""
import os

import pytest

from app.dashboard_backend.static import CSP, MISSING_PAGE, cache_header, safe_file


@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<!doctype html><title>Cole app</title>", encoding="utf-8")
    (d / "assets" / "app-abc123.js").write_text("console.log('app')", encoding="utf-8")
    (d / ".secret").write_text("HIDDEN", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("OUTSIDE", encoding="utf-8")
    return d


# ---------------------------------------------------------------- plain Python
def test_safe_file_finds_real_files(dist):
    assert safe_file(dist, "index.html") == (dist / "index.html").resolve()
    assert safe_file(dist, "assets/app-abc123.js").name == "app-abc123.js"


@pytest.mark.parametrize("bad", ["", "/", "nope.js", "assets", "assets/", "../outside.txt", "assets/../../outside.txt",
                                 "..\\outside.txt", ".secret", "assets/.hidden", "a\x00b", "assets\\app-abc123.js"])
def test_safe_file_refuses_everything_else(dist, bad):
    assert safe_file(dist, bad) is None


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symlinks need privileges on Windows")
def test_safe_file_refuses_a_symlink_out_of_dist(dist, tmp_path):
    (dist / "leak.txt").symlink_to(tmp_path / "outside.txt")
    assert safe_file(dist, "leak.txt") is None


def test_cache_rules():
    assert "immutable" in cache_header("assets/app-abc123.js")
    assert cache_header("index.html") == "no-cache"
    assert cache_header("favicon.svg") == "no-cache"


def test_policy_blocks_foreign_scripts_and_framing():
    assert "script-src 'self'" in CSP and "frame-ancestors 'none'" in CSP and "connect-src 'self'" in CSP
    assert "build" in MISSING_PAGE


# ---------------------------------------------------------------- web
fastapi = pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402


def make(tmp_path, dist):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": "open sesame 1",
                                                   "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    return TestClient(create_app(s, frontend_dist=dist))


def test_root_and_unknown_pages_give_the_app(tmp_path, dist):
    c = make(tmp_path, dist)
    for path in ("/", "/voice", "/some/deep/link"):
        r = c.get(path)
        assert r.status_code == 200 and "Cole app" in r.text, path
        assert r.headers["cache-control"] == "no-cache"
        assert r.headers["x-frame-options"] == "DENY"
        assert "script-src 'self'" in r.headers["content-security-policy"]


def test_assets_are_cached_long(tmp_path, dist):
    r = make(tmp_path, dist).get("/assets/app-abc123.js")
    assert r.status_code == 200 and "console.log" in r.text
    assert "immutable" in r.headers["cache-control"]


def test_missing_asset_is_404_not_the_app(tmp_path, dist):
    c = make(tmp_path, dist)
    assert c.get("/assets/gone.js").status_code == 404
    assert c.get("/favicon.ico").status_code == 404


@pytest.mark.parametrize("path", ["/../outside.txt", "/%2e%2e/outside.txt", "/assets/..%2f..%2foutside.txt",
                                  "/assets/%2e%2e/%2e%2e/outside.txt", "/.secret", "/%2esecret", "/..%5coutside.txt"])
def test_nothing_outside_dist_or_hidden_is_served(tmp_path, dist, path):
    r = make(tmp_path, dist).get(path)
    assert "OUTSIDE" not in r.text and "HIDDEN" not in r.text


def test_api_still_works_and_unknown_api_paths_are_404(tmp_path, dist):
    c = make(tmp_path, dist)
    assert c.get("/api/health").json() == {"ok": True}
    r = c.get("/api/nothing-here")
    assert r.status_code == 404 and "Cole app" not in r.text
    assert c.get("/api").status_code == 404
    assert c.get("/api/me").status_code == 401            # protected routes are untouched by the page routes


def test_api_docs_paths_stay_off(tmp_path, dist):
    c = make(tmp_path, dist)
    for path in ("/docs", "/docs/x", "/redoc", "/openapi.json"):
        r = c.get(path)
        assert r.status_code == 404 and "Cole app" not in r.text, path


def test_reserved_paths():
    from app.dashboard_backend.static import is_reserved
    assert all(is_reserved(p) for p in ("api", "api/x", "docs", "docs/oauth2-redirect", "redoc", "openapi.json"))
    assert not any(is_reserved(p) for p in ("", "voice", "assets/a.js", "apis", "documents"))


def test_missing_build_explains_itself(tmp_path):
    c = make(tmp_path, tmp_path / "not-built")
    r = c.get("/")
    assert r.status_code == 503 and "npm run build" in r.text
    assert c.get("/api/health").status_code == 200        # the API does not depend on the page
