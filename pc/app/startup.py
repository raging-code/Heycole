"""Part 23: start-up helpers. Load the big models side by side in the background, and list the usual spoken replies.

Everything here is best effort: a preload that fails is silent, and the normal code path then loads the model itself
and shows its usual readable error.
"""
from __future__ import annotations

import threading
from typing import List, Optional


def _bg(name: str, fn) -> threading.Thread:
    def run() -> None:
        try:
            fn()
        except Exception:
            pass

    t = threading.Thread(target=run, name="preload-" + name, daemon=True)
    t.start()
    return t


def _load_speaker(vcfg) -> None:
    from .verification import EcapaEmbedder
    from .verification.embedder import model_present
    if model_present(vcfg.resolve(vcfg.model_dir)):
        EcapaEmbedder(vcfg)._ensure()


def start_preload(scfg, vcfg=None, phrase_mode: Optional[bool] = None) -> List[threading.Thread]:
    """Start loading Whisper (and the small wake-phrase model, and the speaker model) in the background."""
    from .asr.transcriber import FasterWhisperBackend
    threads = [_bg("whisper", FasterWhisperBackend(scfg)._ensure)]
    if scfg.wake_model_size and scfg.wake_model_size != scfg.model_size:
        if phrase_mode is None:
            try:
                from .wakeword import effective_mode, load_wakeword_config
                phrase_mode = effective_mode(load_wakeword_config()) == "phrase"
            except Exception:
                phrase_mode = True
        if phrase_mode:
            threads.append(_bg("whisper-wake", FasterWhisperBackend(scfg.wake_config())._ensure))
    if vcfg is not None:
        threads.append(_bg("speaker", lambda: _load_speaker(vcfg)))
    return threads


def preload_speaker_model(vcfg=None) -> threading.Thread:
    """The dashboard: load the speaker model now, so the first Enrol / Test click does not wait for it."""
    def work() -> None:
        from .verification import EcapaEmbedder, load_verification_config
        from .verification.embedder import model_present
        cfg = vcfg or load_verification_config()
        if model_present(cfg.resolve(cfg.model_dir)):
            emb = EcapaEmbedder(cfg)
            emb._ensure()
            emb.warmup()

    return _bg("speaker-dashboard", work)


def common_replies(cfg) -> List[str]:
    """The sentences Cole says most (same wording as the interpreter's confirmations), so they can be made ahead of time."""
    out = ["Done."]
    names = [cfg.spoken_name(d) for d in ("led_1", "led_2", "led_3")] + [cfg.spoken_name("all_leds")]
    for name in names:
        for word in ("on", "off", "blinking", "toggled"):
            out.append(name.capitalize() + " " + word + ".")
    out += ["Beep.", "Beeping.", "Siren on.", "Buzzer off."]
    seen, uniq = set(), []
    for s in out:
        if s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq
