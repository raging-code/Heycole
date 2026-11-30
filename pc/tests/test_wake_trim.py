"""Part 9b: cutting the wake word off the audio before transcription."""
import types

import numpy as np

from app.asr import Outcome, Transcriber, VoiceInput
from app.asr.wake_trim import trim_command, trim_wake_word
from app.verification import AttemptTracker, Band
from tests.test_asr import CFG, NAMES, FakeBackend, FakeVerifier, seg
from tests.test_wakeword import FRAME_S, Rig, silence, speech

SR = 16000
PRE, WAKE, GAP, CMD = 0.10, 0.60, 0.08, 0.90
WAKE_END = PRE + WAKE                      # 0.70 s: where "hey jarvis" ends
CMD_START = WAKE_END + GAP                 # 0.78 s: where the command starts


def make_audio(gap_level=0.002, seed=1):
    """quiet | loud 'wake word' | short quiet gap | loud 'command' (noise bursts, int16)."""
    rng = np.random.default_rng(seed)

    def noise(sec, amp):
        return (rng.standard_normal(int(sec * SR)) * amp * 32767).astype(np.int16)

    return np.concatenate([noise(PRE, 0.002), noise(WAKE, 0.2), noise(GAP, gap_level), noise(CMD, 0.2)])


def test_cut_lands_in_the_gap_when_detection_is_on_time():
    a = make_audio()
    r = trim_wake_word(a, SR, WAKE_END)
    assert r.method == "dip"
    assert WAKE_END - 0.03 <= r.cut_s <= CMD_START          # inside (or at the edge of) the gap
    assert len(r.audio) == len(a) - int(round(r.cut_s * SR))


def test_cut_still_finds_the_gap_when_detection_is_a_little_late_or_early():
    a = make_audio()
    for offset in (WAKE_END + 0.12, WAKE_END - 0.05, WAKE_END + 0.05):
        r = trim_wake_word(a, SR, offset)
        assert r.method == "dip", offset
        assert WAKE_END - 0.03 <= r.cut_s <= CMD_START, offset


def test_very_early_detection_leaves_a_sliver_of_wake_word_but_never_clips_the_command():
    a = make_audio()
    r = trim_wake_word(a, SR, WAKE_END - 0.20)       # gap is outside the search window
    assert r.method == "fallback" and r.cut_s < WAKE_END


def test_never_clips_the_command_even_without_a_gap():
    a = make_audio(gap_level=0.2)                            # no quiet moment at all
    r = trim_wake_word(a, SR, WAKE_END + 0.02)
    assert r.method == "fallback"
    assert r.cut_s <= CMD_START                              # leaves a sliver of wake word, never clips "turn"
    assert abs(r.cut_s - (WAKE_END + 0.02 - 0.10)) < 0.002


def test_nothing_removed_without_a_wake_time_or_too_little_audio():
    a = make_audio()
    assert trim_wake_word(a, SR, 0.0).method == "none"
    assert np.array_equal(trim_wake_word(a, SR, 0.0).audio, a)
    short = a[: int(0.3 * SR)]
    r = trim_wake_word(short, SR, 0.25)
    assert r.method == "none" and len(r.audio) == len(short)


def test_always_keeps_at_least_min_keep_seconds():
    a = make_audio()
    r = trim_wake_word(a, SR, len(a) / SR - 0.05, min_keep_s=0.4)   # wake "detected" almost at the end
    assert len(r.audio) >= int(0.4 * SR) - 1


def test_trim_command_leaves_followups_and_unknown_offsets_whole():
    a = make_audio()
    utt = types.SimpleNamespace(audio=a, sample_rate=SR)
    assert trim_command(types.SimpleNamespace(utterance=utt, followup=True, wake_offset_s=0.7)).cut_s == 0.0
    assert trim_command(types.SimpleNamespace(utterance=utt, followup=False)).cut_s == 0.0
    assert trim_command(types.SimpleNamespace(utterance=utt, followup=False, wake_offset_s=WAKE_END)).cut_s > 0


# ---------------- through the voice chain ----------------
def cmd(offset, followup=False):
    a = make_audio()
    utt = types.SimpleNamespace(audio=a, sample_rate=SR, duration_s=len(a) / SR)
    return types.SimpleNamespace(utterance=utt, followup=followup, wake_offset_s=offset)


def chain(segments, **kw):
    b = FakeBackend(segments)
    return VoiceInput(FakeVerifier([Band.ACCEPTED] * 4), AttemptTracker(3), Transcriber(CFG, b), NAMES, **kw), b


def test_chain_transcribes_only_the_audio_after_the_wake_word():
    vi, b = chain([seg("Turn on the red light.")])
    full = len(make_audio())
    o = vi.process(cmd(WAKE_END))
    assert o.kind is Outcome.COMMAND and o.text == "Turn on the red light."
    assert o.cut_s > 0.5 and len(b.last_audio) == full - int(round(o.cut_s * SR))


def test_chain_speaker_check_still_hears_the_whole_utterance():
    seen = []

    class Spy(FakeVerifier):
        def verify_utterance(self, utt):
            seen.append(len(utt.audio))
            return super().verify_utterance(utt)

    b = FakeBackend([seg("Turn on the red light.")])
    vi = VoiceInput(Spy([Band.ACCEPTED]), AttemptTracker(3), Transcriber(CFG, b), NAMES)
    vi.process(cmd(WAKE_END))
    assert seen == [len(make_audio())]


def test_chain_follow_up_and_trim_off_send_the_whole_audio():
    full = len(make_audio())
    vi, b = chain([seg("turn on")])
    vi.process(cmd(WAKE_END, followup=True))
    assert len(b.last_audio) == full
    vi, b = chain([seg("Hey HRVs, turn on")], trim=False)
    assert vi.process(cmd(WAKE_END)).cut_s == 0.0 and len(b.last_audio) == full


# ---------------- the gate hands over the wake timing ----------------
def test_gate_reports_when_the_wake_word_was_detected():
    r = Rig(None)
    r.push(silence(10) + speech(40) + silence(40), wake_on_chunk=6)
    c = r.gate.get_command(timeout=3)
    r.stop()
    expected = (c.wake.frame - c.utterance.start_frame + 1) * FRAME_S
    assert c.followup is False and abs(c.wake_offset_s - expected) < 1e-9
    assert 0 < c.wake_offset_s < c.utterance.duration_s


def test_gate_followup_has_no_wake_offset():
    r = Rig(None)
    r.push(silence(5) + speech(14) + silence(40), wake_on_chunk=5)
    assert r.gate.get_command(timeout=1.0) is None
    r.push(silence(5) + speech(30) + silence(40))
    c = r.gate.get_command(timeout=3)
    r.stop()
    assert c.followup is True and c.wake_offset_s == 0.0
