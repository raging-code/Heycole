"""Audio device discovery (Part 4). sounddevice/PortAudio is imported lazily."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


class AudioUnavailable(RuntimeError):
    """sounddevice/PortAudio could not be loaded."""


class DeviceNotFound(ValueError):
    pass


def get_sd():
    try:
        import sounddevice as sd
    except (ImportError, OSError) as exc:
        raise AudioUnavailable(
            "Could not load the 'sounddevice' library. Run: pip install sounddevice  "
            f"({type(exc).__name__}: {exc})"
        ) from exc
    return sd


@dataclass(frozen=True)
class DeviceInfo:
    index: int
    name: str
    hostapi: str
    max_input: int
    max_output: int
    default_input: bool
    default_output: bool


def list_devices() -> List[DeviceInfo]:
    sd = get_sd()
    apis = [a["name"] for a in sd.query_hostapis()]
    try:
        din, dout = sd.default.device
    except Exception:
        din = dout = -1
    out = []
    for i, d in enumerate(sd.query_devices()):
        out.append(DeviceInfo(
            index=i, name=d["name"], hostapi=apis[d["hostapi"]],
            max_input=d["max_input_channels"], max_output=d["max_output_channels"],
            default_input=(i == din), default_output=(i == dout),
        ))
    return out


def resolve_device(spec, kind: str, devices: Optional[List[DeviceInfo]] = None) -> Optional[int]:
    """spec: None (system default) | int | "3" | name substring. kind: 'input' | 'output'.

    Returns a PortAudio device index, or None for the system default.
    Name matches prefer the default host API (on Windows this avoids picking the same
    microphone through MME, DirectSound *and* WASAPI).
    """
    if spec is None or spec == "":
        return None
    devices = devices if devices is not None else list_devices()
    usable = [d for d in devices if (d.max_input if kind == "input" else d.max_output) > 0]
    if isinstance(spec, int) or (isinstance(spec, str) and spec.strip().isdigit()):
        idx = int(spec)
        if any(d.index == idx for d in usable):
            return idx
        raise DeviceNotFound(f"Device index {idx} is not a valid {kind} device. {_options(usable)}")
    needle = str(spec).strip().lower()
    matches = [d for d in usable if needle in d.name.lower()]
    if not matches:
        raise DeviceNotFound(f"No {kind} device matching {spec!r}. {_options(usable)}")
    default_api = next((d.hostapi for d in usable if d.default_input or d.default_output), None)
    matches.sort(key=lambda d: (d.hostapi != default_api, d.index))
    return matches[0].index


def _options(devs: List[DeviceInfo]) -> str:
    return "Available: " + "; ".join(f"[{d.index}] {d.name} ({d.hostapi})" for d in devs)
