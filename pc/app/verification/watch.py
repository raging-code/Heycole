"""Part 19: keep the running voice loop in step with the voiceprint stored on disk.

The voice loop used to read the voiceprint once, at start. Deleting the voice on the dashboard only empties
voice_auth.db, so the loop went on recognising the old voice until it was restarted. VoiceprintWatcher.sync() is
called before every voice check and makes the in-memory verifier match the database:

    voice deleted        -> verifier.voiceprint = None   (every voice is NOT_ENROLLED: no command runs)
    voice (re-)enrolled  -> the new voiceprint is used at once
    unreadable / wrong model -> treated as "not enrolled" (fail closed)

The failed-attempt counter and any lock are reset whenever the stored voiceprint changes.
"""
from __future__ import annotations

from typing import Optional


class VoiceprintWatcher:
    def __init__(self, store, verifier, tracker=None):
        self.store = store
        self.verifier = verifier
        self.tracker = tracker
        self._sig = self._signature(verifier.voiceprint)

    @staticmethod
    def _signature(vp):
        return None if vp is None else (vp.enrolled_at, vp.model_id, vp.n_samples)

    def sync(self) -> Optional[str]:
        """Re-read the voiceprint. Returns a short sentence when something changed, otherwise None."""
        problem = ""
        try:
            cur = self.store.load()
        except Exception as exc:   # damaged database, locked file ...: fail closed
            cur, problem = None, f"voiceprint unreadable ({exc})"
        sig = ("error", problem) if problem else self._signature(cur)
        if sig == self._sig:
            return None
        self._sig = sig
        if cur is not None and cur.model_id != self.verifier.embedder.model_id:
            problem = (f"voiceprint was made with '{cur.model_id}' but the active model is "
                       f"'{self.verifier.embedder.model_id}'")
            cur = None
        self.verifier.voiceprint = cur
        if self.tracker is not None:
            self.tracker.reset()
        if problem:
            return problem + ": no voice is accepted until you enrol again"
        if cur is None:
            return "voiceprint deleted: no voice is accepted until you enrol again"
        return "voiceprint changed: the new voice is in use"
