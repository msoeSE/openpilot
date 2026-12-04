#!/usr/bin/env python3
"""Reproduce the original, synthesized alert assets; no sampled OEM audio."""
import hashlib
import json
import wave
from pathlib import Path

import numpy as np

from openpilot.sunnypilot.selfdrive.ui.alert_sound_profiles import ALERT_FILES, PROFILES, SAMPLE_RATE, read_sound

ROOT = Path(__file__).resolve().parents[2] / "selfdrive/assets/sounds"


def plucked(name: str, frames: int) -> np.ndarray:
  """Original guitar-like modal synthesis: pluck harmonics decay at different rates."""
  duration = frames / SAMPLE_RATE
  if name == "promptRepeat":
    notes, spacing, sustain = [660, 830], 0.30, 0.72
  elif name == "promptDistracted":
    notes, spacing, sustain = [740, 990, 740], 0.23, 0.40
  elif name == "warningSoft":
    notes, spacing, sustain = [880, 1175, 880, 1175], 0.33, 0.47
  else:
    notes, spacing, sustain = [990, 1485, 990, 1485], duration / 4, duration / 4 * 0.90
  output = np.zeros(frames, dtype=np.float64)
  for i, note in enumerate(notes):
    frequency = note * 0.125  # Three octaves below the original chime notes.
    start = round((0.005 + i * spacing) * SAMPLE_RATE)
    n = min(round(sustain * SAMPLE_RATE), frames - start)
    t = np.arange(n) / SAMPLE_RATE
    tone = np.zeros(n)
    # A pluck near the bridge excites a broad harmonic spectrum. Higher
    # partials fade faster, leaving a warm string fundamental and body tone.
    for harmonic in range(1, 19):
      amplitude = np.sin(np.pi * harmonic * 0.23) / harmonic ** 1.35
      decay = (0.38 if name.startswith("prompt") else 0.42) / (1 + 0.13 * (harmonic - 1))
      tone += amplitude * np.sin(2 * np.pi * frequency * harmonic * t) * np.exp(-t / decay)
    # A quiet, deterministic, low-pass pick transient gives a tactile attack.
    rng = np.random.default_rng(1200 + i)
    pick = np.convolve(rng.standard_normal(n), np.ones(9) / 9, mode="same")
    tone += 0.035 * pick * np.exp(-t / 0.009)
    envelope = np.ones(n)
    attack = min(round(0.004 * SAMPLE_RATE), n // 2)
    release = min(round(0.035 * SAMPLE_RATE), n // 2)
    envelope[:attack] = (1 - np.cos(np.linspace(0, np.pi, attack))) / 2
    envelope[-release:] = (1 + np.cos(np.linspace(0, np.pi, release))) / 2
    output[start:start+n] += tone * envelope
  return output


def synthesize(profile: str, name: str, frames: int) -> np.ndarray:
  if profile not in PROFILES[1:]:
    raise ValueError(f"Unknown custom profile: {profile}")
  if profile == "guitar":
    return plucked(name, frames)
  duration = frames / SAMPLE_RATE
  # Increasing density, pitch contrast, harmonics, and attack speed encode urgency.
  if name == "promptRepeat":
    notes, spacing, length, attack = [660, 830], 0.30, 0.28, 0.035
  elif name == "promptDistracted":
    notes, spacing, length, attack = [740, 990, 740], 0.23, 0.21, 0.025
  elif name == "warningSoft":
    notes, spacing, length, attack = [880, 1175, 880, 1175], 0.33, 0.25, 0.012
  else:
    notes, spacing, length, attack = [990, 1485, 990, 1485], duration / 4, duration / 4 * 0.86, 0.006
  data = np.zeros(frames, dtype=np.float64)
  for i, frequency in enumerate(notes):
    frequency *= 0.25  # Two octaves below the original chime notes.
    start = round((0.005 + i * spacing) * SAMPLE_RATE)
    n = min(round(length * SAMPLE_RATE), frames - start)
    t = np.arange(n) / SAMPLE_RATE
    # Raised-cosine edges prevent abrupt waveform discontinuities.
    env = np.ones(n)
    rise = min(round(attack * SAMPLE_RATE), n // 2)
    fall = min(round((0.055 if "prompt" in name else 0.025) * SAMPLE_RATE), n // 2)
    env[:rise] = (1 - np.cos(np.linspace(0, np.pi, rise))) / 2
    env[-fall:] = (1 + np.cos(np.linspace(0, np.pi, fall))) / 2
    tone = np.sin(2 * np.pi * frequency * t)
    tone += 0.22 * np.sin(2 * np.pi * frequency * 2 * t) + 0.08 * np.sin(2 * np.pi * frequency * 3 * t)
    env *= np.exp(-1.4 * t / length)
    data[start:start+n] += tone * env
  return data


def main():
  manifest = {"origin": "Original additive synthesis; no Genesis or other OEM recordings", "sample_rate": SAMPLE_RATE, "assets": {}}
  for profile in PROFILES[1:]:
    folder = ROOT / "profiles" / profile
    folder.mkdir(parents=True, exist_ok=True)
    for name, filename in ALERT_FILES.items():
      stock = read_sound(ROOT / filename)
      data = synthesize(profile, name, len(stock))
      # A small energy margin absorbs PCM quantization without attenuating alerts.
      target_rms = float(np.sqrt(np.mean(stock.astype(np.float64) ** 2))) * 1.05
      data *= target_rms / np.sqrt(np.mean(data ** 2))
      if np.max(np.abs(data)) > (0.98 if profile == "guitar" else 0.95):
        raise ValueError(f"Clipping headroom too small: {profile}/{name}")
      pcm = np.round(data * 32768).astype("<i2")
      path = folder / filename
      with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        wav.writeframes(pcm.tobytes())
      manifest["assets"][f"{profile}/{filename}"] = {
        "alert": name, "frames": len(pcm), "rms": round(float(np.sqrt(np.mean((pcm.astype(float) / 32768) ** 2))), 6),
        "peak": round(float(np.max(np.abs(pcm.astype(float))) / 32768), 6), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
      }
  (ROOT / "profiles/manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
  main()
