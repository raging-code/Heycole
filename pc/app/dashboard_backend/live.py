"""Live events for the dashboard (Part 11D): WebSocket  /api/ws

The voice loop and this server are separate programs. The voice loop saves each event to activity.db
(see app.activity.Reporter); this server tails that file and pushes new rows to every connected browser.

Browsers cannot set an Authorization header on a WebSocket, and a token in the URL ends up in logs, so the
login token is sent as the FIRST MESSAGE instead:

    -> {"type": "auth", "token": "<from /api/login>", "replay": 20}      replay (0-100) is optional
    <- {"type": "ready", "last_id": 123, "replay": 20}
    <- {"type": "event", "event": {"id": 124, "ts": 1.7e9, "type": "heard", "data": {...}}}
    <- {"type": "hb", "ts": ...}            every 15 s, so a dead connection is noticed
    -> {"type": "ping"}   <- {"type": "pong"}

Closing codes: 4401 not logged in / token expired / no auth in time, 4429 too many viewers,
1009 message too big, 1011 the history could not be read.
Nothing can be sent TO the Pi or the voice loop through this socket: it only receives.
"""
# NOTE: no `from __future__ import annotations` here. FastAPI reads the type hint `ws: WebSocket` at runtime,
# and WebSocket is imported inside register_live_routes. With postponed annotations the hint becomes a string
# FastAPI cannot resolve, so it treats `ws` as a required query parameter and closes every socket (code 1008).
import asyncio
import json
import time
from typing import Any, Dict, List, Optional, Tuple

from ..activity import ActivityLog
from .auth import AuthError, TokenSigner

AUTH_TIMEOUT_S = 5.0
MAX_CLIENT_MESSAGE = 2048
MAX_VIEWERS = 5
MAX_REPLAY = 100
HEARTBEAT_S = 15.0
POLL_S = 0.5
MAX_POLL_FAILURES = 5


class WSAuthError(Exception):
    pass


def parse_auth(raw: str, signer: TokenSigner) -> Tuple[Dict[str, Any], int]:
    """Check the first message. Returns (token payload, replay count). Raises WSAuthError."""
    if not isinstance(raw, str) or len(raw) > MAX_CLIENT_MESSAGE:
        raise WSAuthError("login required")
    try:
        msg = json.loads(raw)
    except ValueError:
        raise WSAuthError("login required")
    if not isinstance(msg, dict) or msg.get("type") != "auth" or not isinstance(msg.get("token"), str):
        raise WSAuthError("login required")
    try:
        payload = signer.verify(msg["token"].strip())
    except AuthError:
        raise WSAuthError("login required")
    replay = msg.get("replay", 0)
    if isinstance(replay, bool) or not isinstance(replay, int):
        replay = 0
    return payload, max(0, min(replay, MAX_REPLAY))


class EventTail:
    """Follows activity.db: each poll() returns the events saved since the last one, oldest first."""

    def __init__(self, log: ActivityLog, start_after: Optional[int] = None, batch: int = 100):
        self.log, self.batch = log, batch
        self.last_id = log.last_id() if start_after is None else int(start_after)

    def backlog(self, n: int) -> List[Dict[str, Any]]:
        """The last `n` events, oldest first. Moves the position to the newest one."""
        items = list(reversed(self.log.recent(n))) if n > 0 else []
        if items:
            self.last_id = max(self.last_id, items[-1]["id"])
        return items

    def poll(self) -> List[Dict[str, Any]]:
        rows = self.log.since(self.last_id, self.batch)
        if rows:
            self.last_id = rows[-1]["id"]
        elif self.last_id > self.log.last_id():
            self.last_id = self.log.last_id()      # the database was cleared or replaced: start following again
        return rows


def register_live_routes(app) -> None:
    from fastapi import WebSocket, WebSocketDisconnect

    app.state.ws_viewers = 0
    app.state.ws_poll_interval = POLL_S             # tests lower this
    app.state.ws_heartbeat = HEARTBEAT_S

    def get_log() -> ActivityLog:
        getter = getattr(app.state, "get_activity", None)
        if getter is not None:
            return getter()
        if app.state.activity is None:
            app.state.activity = ActivityLog()
        return app.state.activity

    @app.websocket("/api/ws")
    async def live(ws: WebSocket):
        await ws.accept()
        if app.state.ws_viewers >= MAX_VIEWERS:
            await ws.close(code=4429)
            return
        app.state.ws_viewers += 1
        send_lock = asyncio.Lock()

        async def send(obj: Dict[str, Any]) -> None:
            async with send_lock:
                await ws.send_text(json.dumps(obj, ensure_ascii=False))

        try:
            try:
                raw = await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT_S)
                payload, replay = parse_auth(raw, app.state.signer)
            except (asyncio.TimeoutError, WSAuthError, KeyError, RuntimeError):
                await send({"type": "error", "message": "login required"})
                await ws.close(code=4401)
                return
            tail = EventTail(get_log())
            backlog = tail.backlog(replay)
            await send({"type": "ready", "last_id": tail.last_id, "replay": len(backlog)})
            for ev in backlog:
                await send({"type": "event", "event": ev})

            async def reader() -> None:
                while True:
                    text = await ws.receive_text()
                    if len(text) > MAX_CLIENT_MESSAGE:
                        await ws.close(code=1009)
                        return
                    try:
                        msg = json.loads(text)
                    except ValueError:
                        continue
                    if isinstance(msg, dict) and msg.get("type") == "ping":
                        await send({"type": "pong"})

            async def writer() -> None:
                failures, last_hb = 0, time.monotonic()
                while True:
                    if float(payload.get("exp", 0)) < time.time():
                        await send({"type": "error", "message": "login expired"})
                        await ws.close(code=4401)
                        return
                    try:
                        rows = await asyncio.to_thread(tail.poll)
                        failures = 0
                    except Exception:
                        rows, failures = [], failures + 1
                        if failures >= MAX_POLL_FAILURES:
                            await send({"type": "error", "message": "activity history unavailable"})
                            await ws.close(code=1011)
                            return
                    for ev in rows:
                        await send({"type": "event", "event": ev})
                    if time.monotonic() - last_hb >= app.state.ws_heartbeat:
                        last_hb = time.monotonic()
                        await send({"type": "hb", "ts": time.time()})
                    await asyncio.sleep(app.state.ws_poll_interval)

            tasks = [asyncio.create_task(reader()), asyncio.create_task(writer())]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        except WebSocketDisconnect:
            pass
        except Exception:
            try:
                await ws.close(code=1011)
            except Exception:
                pass
        finally:
            app.state.ws_viewers -= 1
