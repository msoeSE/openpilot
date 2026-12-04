#!/usr/bin/env python3
"""SSH settings and ignition-off auditions. Run with --help for commands."""
import argparse
import fcntl
import json
import math
import time
from pathlib import Path

import numpy as np

from openpilot.sunnypilot.selfdrive.ui.alert_sound_profiles import (
  ALERT_FILES, GAIN_KEYS, MAX_GAIN, MIN_GAIN, PROFILE_KEY, PROFILES, SAFETY_KEY, SAMPLE_RATE,
  ProfileLibrary, SoundSettings, offroad_allowed, read_document, settings_path, write_document,
)

ROOT = Path(__file__).resolve().parents[2] / "selfdrive/assets/sounds"
PREVIEW_SECONDS = 6
RECEIPT_SECONDS = 600


def set_value(document: dict, key: str, value: str) -> dict:
  result = document.copy()
  if key == PROFILE_KEY:
    if value not in PROFILES:
      raise ValueError(f"Choose one of {PROFILES}")
    result[key] = value
  elif key == SAFETY_KEY:
    if value != "stock":
      raise ValueError("Use preview followed by validate-safety while parked to select a custom immediate warning")
    result[key] = "stock"
    result.pop("validatedSafety", None)
  elif key in GAIN_KEYS.values():
    gain = float(value)
    if not math.isfinite(gain) or not MIN_GAIN <= gain <= MAX_GAIN:
      raise ValueError(f"Gain must be {MIN_GAIN}–{MAX_GAIN}; reductions below stock are disabled")
    result[key] = gain
  else:
    raise ValueError("Unknown setting")
  return result


class OffroadGuard:
  def __init__(self, params):
    from cereal import messaging
    self.params = params
    self.sm = messaging.SubMaster(["deviceState", "pandaStates"])

  def allowed(self):
    self.sm.update(0)
    return offroad_allowed(self.params, self.sm, time.monotonic())

  def require(self):
    if not self.allowed():
      raise RuntimeError("Requires fresh device/panda telemetry, ignition OFF, disengaged, offroad, and driver-camera preview closed")

  def wait_ready(self):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
      if self.allowed():
        return
      time.sleep(0.05)
    self.require()


class PreviewPlayback:
  """A short permission lease silences audio if the monitoring loop stalls."""
  def __init__(self, samples: np.ndarray):
    self.samples = samples
    self.position = 0
    self.allowed_until = 0.
    self.aborted = False

  def read(self, frames: int, now: float) -> np.ndarray:
    output = np.zeros(frames, dtype=np.float32)
    if now >= self.allowed_until:
      self.aborted = True
      return output
    length = min(frames, len(self.samples) - self.position)
    output[:length] = self.samples[self.position:self.position + length]
    self.position += length
    return output


def preview(library, profile, name, settings, guard):
  import sounddevice as sd
  from openpilot.selfdrive.ui.soundd import ALERT_RAMP_TIME, MAX_VOLUME, MIN_VOLUME

  guard.wait_ready()
  if name not in library.sounds[profile]:
    raise ValueError("Custom asset failed validation; refusing to audition stock under a custom name")
  data = library.sound(profile, name)
  frames = SAMPLE_RATE * PREVIEW_SECONDS
  samples = np.tile(data, math.ceil(frames / len(data)))[:frames]
  # Fixed starting level makes stock/custom comparisons reproducible. The
  # immediate warning includes the entire stock four-second escalation.
  volume = np.full(frames, MIN_VOLUME)
  if name == "warningImmediate":
    volume = np.interp(np.arange(frames) / SAMPLE_RATE, [0, ALERT_RAMP_TIME], [MIN_VOLUME, MAX_VOLUME])
  # Validate the safety timbre at unity gain, even if a boost is configured.
  gain = 1.0 if name == "warningImmediate" else settings.gains.get(name, 1.0)
  samples = (samples * np.minimum(MAX_VOLUME, volume * gain)).astype(np.float32)
  playback = PreviewPlayback(samples)

  def callback(out, count, callback_time, status):
    out[:, 0] = playback.read(count, time.monotonic())
    if status or playback.aborted:
      playback.aborted = True
      out.fill(0)
      raise sd.CallbackAbort
    if playback.position == len(samples):
      raise sd.CallbackStop

  print(f"Playing {profile}/{name} for {PREVIEW_SECONDS}s; immediate warnings reach stock maximum. Ctrl-C stops.")
  guard.require()
  playback.allowed_until = time.monotonic() + 0.15
  # Small blocks bound stop latency; this never publishes driving alerts or
  # changes manager/Quiet Mode state. The normal soundd is off when guarded.
  with sd.OutputStream(channels=1, samplerate=SAMPLE_RATE, blocksize=960, callback=callback) as stream:
    while stream.active:
      if not guard.allowed():
        playback.allowed_until = 0
        playback.aborted = True
        stream.abort()
        break
      playback.allowed_until = time.monotonic() + 0.15
      time.sleep(0.02)
  guard.require()
  if playback.aborted or playback.position != len(samples):
    raise RuntimeError("Preview interrupted; safety validation has not been granted")


def boot_id():
  return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def validation_receipt(library, profile, now, boot):
  fingerprint = library.fingerprints.get(profile)
  if fingerprint is None:
    raise ValueError("A complete valid custom profile is required")
  return {"profile": profile, "fingerprint": fingerprint, "completed": now, "boot": boot}


def validate_safety(document, receipt, library, profile, now, boot):
  expected = library.fingerprints.get(profile)
  completed = receipt.get("completed")
  if (expected is None or receipt.get("profile") != profile or receipt.get("fingerprint") != expected or receipt.get("boot") != boot
      or type(completed) not in (int, float) or not 0 <= now - completed <= RECEIPT_SECONDS):
    raise ValueError("Preview this profile's immediate warning successfully within the last ten minutes on this boot first")
  return {**document, SAFETY_KEY: profile, "validatedSafety": expected}


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("show")
  commands.add_parser("reset")
  setter = commands.add_parser("set")
  setter.add_argument("key", choices=[PROFILE_KEY, SAFETY_KEY, *GAIN_KEYS.values()])
  setter.add_argument("value")
  audition = commands.add_parser("preview")
  audition.add_argument("profile", choices=PROFILES)
  audition.add_argument("alert", choices=ALERT_FILES)
  audition.add_argument("--parked", required=True, action="store_true", help="Confirm the vehicle is physically parked with ignition off")
  validate = commands.add_parser("validate-safety")
  validate.add_argument("profile", choices=PROFILES[1:])
  validate.add_argument("--parked", required=True, action="store_true")
  validate.add_argument("--confirm-audible", required=True, action="store_true", help="Confirm the preview is clearly audible and recognizably urgent")
  args = parser.parse_args()

  from openpilot.common.params import Params
  params = Params()
  path = settings_path(params)
  library = ProfileLibrary(ROOT)
  receipt_path = path.with_suffix(".preview.json")
  path.parent.mkdir(parents=True, exist_ok=True)
  # Serializes configuration edits and auditions from multiple SSH sessions.
  with path.with_suffix(".lock").open("w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    document = read_document(path)
    settings = SoundSettings.parse(document, library.fingerprints)
    if args.command == "show":
      print(json.dumps({"path": str(path), "requested": document, "effective": {
        PROFILE_KEY: settings.profile, SAFETY_KEY: settings.safety_profile,
        **{GAIN_KEYS[name]: settings.gains[name] for name in ALERT_FILES},
      }, "asset_errors": library.errors}, indent=2))
    elif args.command == "reset":
      write_document(path, {})
      receipt_path.unlink(missing_ok=True)
      print("Stock profiles and gains restored; a playing alert finishes with its existing settings.")
    elif args.command == "set":
      write_document(path, set_value(document, args.key, args.value))
      print("Saved; soundd polls every second and applies changes between alerts.")
    elif args.command == "preview":
      receipt_path.unlink(missing_ok=True)
      guard = OffroadGuard(params)
      preview(library, args.profile, args.alert, settings, guard)
      if args.alert == "warningImmediate" and args.profile != "stock":
        write_document(receipt_path, validation_receipt(library, args.profile, time.monotonic(), boot_id()))
      print("Preview complete. No sound profile selection was changed.")
    elif args.command == "validate-safety":
      guard = OffroadGuard(params)
      guard.wait_ready()
      result = validate_safety(document, read_document(receipt_path), library, args.profile, time.monotonic(), boot_id())
      guard.require()
      write_document(path, result)
      receipt_path.unlink(missing_ok=True)
      print(f"Selected {args.profile} immediate warning after your parked audibility confirmation.")


if __name__ == "__main__":
  try:
    main()
  except (OSError, ValueError, RuntimeError) as e:
    raise SystemExit(str(e)) from e
