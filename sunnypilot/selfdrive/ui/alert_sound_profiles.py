"""Optional sound assets and atomic, Python-only settings for prebuilt releases.

No Params registry changes: this branch ships a compiled ARM Params module.
The settings live alongside (never inside) its managed key directory.
"""
import hashlib
import json
import math
import os
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SAMPLE_RATE = 48000
PROFILES = ("stock", "genesis", "minimalist")
ALERT_FILES = {
  "promptRepeat": "prompt.wav",
  "promptDistracted": "prompt_distracted.wav",
  "warningSoft": "warning_soft.wav",
  "warningImmediate": "warning_immediate.wav",
}
GAIN_KEYS = {name: "AlertSoundGain" + name[0].upper() + name[1:] for name in ALERT_FILES}
PROFILE_KEY = "AlertSoundProfile"
SAFETY_KEY = "AlertSafetySoundProfile"
MIN_GAIN = 1.0
MAX_GAIN = 1.15
SCHEMA = 1


def settings_path(params) -> Path:
  key_dir = Path(params.get_param_path())
  return key_dir.parent / "alert_sound_profiles" / (key_dir.name + ".json")


def read_document(path: Path) -> dict:
  try:
    with path.open("rb") as f:
      raw = f.read(16385)
    if len(raw) > 16384:
      return {}
    value = json.loads(raw)
    return value if isinstance(value, dict) and value.get("version") == SCHEMA else {}
  except (OSError, ValueError, UnicodeError, RecursionError):
    return {}


def write_document(path: Path, value: dict) -> None:
  """Replace the entire settings snapshot atomically and durably."""
  path.parent.mkdir(parents=True, exist_ok=True)
  fd, tmp = tempfile.mkstemp(prefix=".alert-sounds-", dir=path.parent)
  try:
    with os.fdopen(fd, "w") as f:
      json.dump({**value, "version": SCHEMA}, f, sort_keys=True, allow_nan=False)
      f.write("\n")
      f.flush()
      os.fsync(f.fileno())
    os.replace(tmp, path)
    dir_fd = os.open(path.parent, os.O_RDONLY)
    try:
      os.fsync(dir_fd)
    finally:
      os.close(dir_fd)
  finally:
    if os.path.exists(tmp):
      os.unlink(tmp)


@dataclass(frozen=True)
class SoundSettings:
  profile: str = "stock"
  safety_profile: str = "stock"
  gains: dict[str, float] = field(default_factory=dict)

  @classmethod
  def parse(cls, value: dict, fingerprints: dict[str, str]):
    profile = value.get(PROFILE_KEY, "stock")
    safety = value.get(SAFETY_KEY, "stock")
    if profile not in PROFILES:
      profile = "stock"
    if not isinstance(safety, str) or safety not in fingerprints or value.get("validatedSafety") != fingerprints.get(safety):
      safety = "stock"
    gains = {}
    for name, key in GAIN_KEYS.items():
      gain = value.get(key, MIN_GAIN)
      if type(gain) not in (float, int) or (type(gain) is float and not math.isfinite(gain)):
        gain = MIN_GAIN
      gains[name] = min(MAX_GAIN, max(MIN_GAIN, gain))
    return cls(profile, safety, gains)


def read_sound(path: Path) -> np.ndarray:
  with wave.open(str(path), "rb") as wav:
    if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, SAMPLE_RATE, "NONE"):
      raise ValueError(f"Invalid PCM format: {path.name}")
    frames = wav.getnframes()
    if not 0 < frames <= SAMPLE_RATE * 5:
      raise ValueError(f"Invalid duration: {path.name}")
    raw = wav.readframes(frames)
    if len(raw) != frames * 2:
      raise ValueError(f"Truncated WAV: {path.name}")
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768


class ProfileLibrary:
  """Preload once, outside the audio callback. A bad custom asset falls back."""
  def __init__(self, root: Path):
    self.sounds = {"stock": {name: read_sound(root / filename) for name, filename in ALERT_FILES.items()}}
    self.fingerprints: dict[str, str] = {}
    self.errors: list[str] = []
    for profile in PROFILES[1:]:
      sounds = {}
      digest = hashlib.sha256(f"alert-sounds-v{SCHEMA}:{profile}".encode())
      for name, filename in ALERT_FILES.items():
        try:
          data = read_sound(root / "profiles" / profile / filename)
          stock = self.sounds["stock"][name]
          # Preserve exact repeat periods and reject lower-energy replacements.
          # RMS is a digital check, not a claim of equal perceived loudness.
          if len(data) != len(stock) or np.mean(data ** 2) < np.mean(stock ** 2):
            raise ValueError("duration or energy differs from safety bounds")
          sounds[name] = data
          digest.update(name.encode())
          digest.update(data.tobytes())
        except (OSError, ValueError, EOFError, wave.Error) as e:
          self.errors.append(f"{profile}/{name}: {e}; using stock")
      self.sounds[profile] = sounds
      # Require a complete profile before it can be validated as a safety profile.
      if len(sounds) == len(ALERT_FILES):
        self.fingerprints[profile] = digest.hexdigest()

  def sound(self, profile: str, name: str) -> np.ndarray:
    return self.sounds.get(profile, {}).get(name, self.sounds["stock"][name])

  def select(self, settings: SoundSettings) -> dict[str, np.ndarray]:
    return {name: self.sound(settings.safety_profile if name == "warningImmediate" else settings.profile, name) for name in ALERT_FILES}


def boosted_volume(volume: float, gain: float, maximum: float) -> float:
  # Never lower the ambient/ramp result or raise the existing maximum.
  return min(maximum, volume * gain)


def offroad_allowed(params, sm, now: float) -> bool:
  """Fail closed on stale telemetry, ignition, engagement, or driver preview."""
  if not params.get_bool("IsOffroad") or any(params.get_bool(k) for k in ("IsOnroad", "IsEngaged", "IsDriverViewEnabled")):
    return False
  for service in ("deviceState", "pandaStates"):
    if not sm.valid[service] or not sm.alive[service] or not 0 <= now - sm.recv_time[service] < 2.0:
      return False
  pandas = sm["pandaStates"]
  return bool(len(pandas)) and not sm["deviceState"].started and not any(p.ignitionLine or p.ignitionCan for p in pandas)
