# Custom alert sounds for g80-electrified

This optional feature adds two original sound profiles for the four audible
Quiet Mode alerts. **Stock is the default for every alert.** Selecting a general
profile leaves the immediate warning on stock until a separate parked audition
and explicit audibility confirmation. Nothing in this feature deploys software,
changes branches on a device, or changes alert triggers.

The two custom choices are `genesis` (two octaves below the original chime
compositions) and `guitar` (plucked strings, three octaves below those original
notes). The eight shipped WAVs exactly match the selected listening previews.

| Alert | Genesis-inspired, two octaves lower | Plucked guitar, three octaves lower |
| --- | --- | --- |
| `promptRepeat` | Warm rising two-note chime, rounded attack | Warm rising pair of plucked strings |
| `promptDistracted` | Distinct three-note attention chime | Distinct three-note plucked pattern |
| `warningSoft` | Four assertive alternating harmonic tones | Four firm alternating plucks |
| `warningImmediate` | Rapid, layered alternating warning | Rapid alternating plucks with short tails |

“Genesis-inspired” describes an original warm automotive timbre. These are
additive synthesizer compositions, not recordings or reproductions of Genesis
sounds, and are not affiliated with or approved by Genesis.
The guitar timbre uses decaying string harmonics and a quiet synthesized pick
transient; it does not use sampled guitar recordings.

## Repository and release compatibility

The implementation was based on `msoeSE/openpilot`, branch `g80-electrified`,
commit `4694190af2c10ed5ff7e71486c185e70f4032fcf`. This is a **prebuilt ARM
release** with a `prebuilt` marker and compiled `common/params_pyx.so`, but no
root SConstruct or common/SConscript. There was no top-level Actions workflow
in this checkout; only workflows belonging to vendored dependencies.

Editing `common/params_keys.h` alone would not register new keys in that binary.
The feature therefore uses a Python-only settings store and a dedicated CLI.
Do **not** use `python -m openpilot.common.params AlertSoundProfile ...` on this
release; these are settings of the new CLI, not compiled Params keys.

Settings are stored atomically in
`/data/params/alert_sound_profiles/d.json` on a normal device. The location is
derived from `Params.get_param_path()` and respects alternative parameter roots
and prefixes. It is a sibling of the managed `d` directory: the existing
`Params.clearAll()` deletes unregistered files *inside* `d`, so putting new
keys there would lose settings. No existing Params keys or binaries are changed.

The settings survive restarts and software updates that retain this feature
and the data partition. They are not included in the existing Params/sunnylink
backup system. Updates without this feature ignore them; factory resets may
erase them. Switching back to a build with this feature reuses saved settings.
Changing any custom sound invalidates safety validation on soundd restart.
The former `minimalist` profile is no longer shipped or accepted by the CLI.
Saved selections of that retired profile fall back to stock. Validation of the
earlier, higher-pitched Genesis assets does not authorize the new Genesis sounds.

## Listen on a computer

All eight WAVs are in [`selfdrive/assets/sounds/profiles`](../selfdrive/assets/sounds/profiles).
They are 48 kHz, mono, signed 16-bit little-endian PCM. Each file is one complete
repeat period. Files have the exact frame count of the corresponding stock WAV:

| Alert | Filename within each profile | Frames | Repeat period |
| --- | --- | ---: | ---: |
| `promptRepeat` | `prompt.wav` | 72,299 | 1.50623 s |
| `promptDistracted` | `prompt_distracted.wav` | 42,809 | 0.89185 s |
| `warningSoft` | `warning_soft.wav` | 76,860 | 1.60125 s |
| `warningImmediate` | `warning_immediate.wav` | 34,131 | 0.71106 s |

For example, on macOS:

```sh
afplay selfdrive/assets/sounds/profiles/genesis/prompt.wav
afplay selfdrive/assets/sounds/profiles/guitar/warning_immediate.wav
```

Computer playback demonstrates timbre only. It does not reproduce the comma
speaker, cabin acoustics, ambient compensation, or escalation. The raw WAV is
not attenuated by soundd's normal gain. Use a comfortable computer volume.

## SSH configuration after a separately arranged installation

These commands are provided for a future installation of this feature. Run
them from `/data/openpilot` in its normal Python environment. No installation
or vehicle commands were run during development.

```sh
cd /data/openpilot
python -m openpilot.tools.audio.alert_sounds show
python -m openpilot.tools.audio.alert_sounds set AlertSoundProfile genesis
# Or: stock / guitar
```

`AlertSoundProfile` selects `promptRepeat`, `promptDistracted`, and `warningSoft`.
`AlertSafetySoundProfile` independently selects `warningImmediate` and defaults
to `stock`. A custom immediate warning cannot be selected through `set`.

The optional gain settings are:

| Setting | Default | Allowed range |
| --- | ---: | ---: |
| `AlertSoundGainPromptRepeat` | 1.0 | 1.0–1.15 |
| `AlertSoundGainPromptDistracted` | 1.0 | 1.0–1.15 |
| `AlertSoundGainWarningSoft` | 1.0 | 1.0–1.15 |
| `AlertSoundGainWarningImmediate` | 1.0 | 1.0–1.15 |

```sh
python -m openpilot.tools.audio.alert_sounds set AlertSoundGainPromptRepeat 1.05
```

These are linear gain multipliers, not volume percentages or calibrated decibels.
All four alerts are attention/safety related: **no reduction below stock gain is
offered**. The intent is a less jarring timbre, not a quieter safety signal. The
ambient-dependent stock gain is multiplied by the setting and capped at the
unchanged stock maximum, `1.0`. Stock `MIN_VOLUME`, the device-specific logarithmic
volume mapping, ambient filter, and maximum remain unchanged. In particular,
`MIN_VOLUME=0.1` is an input to the existing volume mapping, not a newly imposed
floor on its mapped output. At maximum, a boost does not increase volume further.

Missing/invalid settings use stock defaults; numeric gains read from manually
edited files are conservatively clamped. The CLI rejects out-of-range input.
Use the CLI, which serializes edits and writes with atomic rename and fsync.

## Parked previews and immediate-warning opt-in

Physically park the vehicle, turn ignition **off**, remain disengaged, and close
driver-camera preview. Keep the comma device awake with the normal manager
running so current device/panda telemetry is available. Merely stopping the
vehicle while it is onroad is insufficient.

```sh
python -m openpilot.tools.audio.alert_sounds preview stock promptRepeat --parked
python -m openpilot.tools.audio.alert_sounds preview genesis promptRepeat --parked
python -m openpilot.tools.audio.alert_sounds preview guitar promptDistracted --parked
python -m openpilot.tools.audio.alert_sounds preview genesis warningSoft --parked
python -m openpilot.tools.audio.alert_sounds preview stock warningImmediate --parked
python -m openpilot.tools.audio.alert_sounds preview genesis warningImmediate --parked
```

Each audition lasts six seconds, repeating the sound. Prompts/soft warnings use
the stock starting volume of `0.1` with the configured boost. Immediate previews
use unity gain and ramp from `0.1` to the stock maximum over four seconds, then
continue at maximum. This fixed reference allows stock/custom comparisons;
parked auditions do not simulate live cabin-noise compensation. Ctrl-C stops.

The utility checks `IsOffroad`, `IsOnroad`, `IsEngaged`, driver-preview state,
fresh valid/live `deviceState` and `pandaStates`, and both ignition flags. It
checks throughout playback, aborts on any failure, and uses 20 ms audio blocks
plus a 150 ms permission lease to silence audio if the monitoring loop stalls.
Hardware buffering can add latency. It never publishes driving alerts, changes
Quiet Mode, stops soundd, or alters the manager. Offroad operation is required
because the existing manager runs soundd onroad and in driver-camera preview.

After a successful custom immediate-warning audition, confirm that it is
unmistakably audible and recognizably urgent **while still parked**:

```sh
python -m openpilot.tools.audio.alert_sounds validate-safety genesis --parked --confirm-audible
```

This explicitly selects the custom immediate warning. Confirmation requires a
completed immediate preview within ten minutes, on the same device boot, for
the same profile and asset fingerprint. An aborted audition does not qualify.
Starting any new audition or resetting clears the prior receipt. Previewing
alone never selects a profile. The confirmation is a user's audibility judgment,
not an automatic or professional acoustic certification. Settings files are
user-controlled; this gate prevents accidental selection, not deliberate edits
by a privileged user.

If the sound is unclear, confusing, or insufficiently urgent, retain stock.
No parked preview can establish audibility in every driving/noise condition.

## Reload, fallback, and restoration

Soundd polls settings once per second on its control thread. A complete settings
snapshot becomes active while idle or when a different alert starts. A setting
change never restarts, splices, changes the gain of, or postpones an alert already
playing. A continuous alert keeps its old settings until it ends or changes;
this also applies to reset. Audio callback access and alert transitions share a
short lock; filesystem reads and WAV loading never happen in the callback.

```sh
# Restore only the immediate warning:
python -m openpilot.tools.audio.alert_sounds set AlertSafetySoundProfile stock
# Restore all sounds and gains, and revoke validation:
python -m openpilot.tools.audio.alert_sounds reset
```

Custom WAVs are loaded once at soundd startup, checked for format, completeness,
stock frame length, and at least stock whole-cycle digital RMS energy. Missing,
corrupt, short, silent, or otherwise rejected custom assets individually fall
back to stock. A complete valid profile is required for safety validation. The
stock files are untouched; broken stock assets remain a base-installation error.
Changed WAV files require a soundd restart while offroad; ordinary settings need
no reboot or redeployment. The CLI's `show` reports saved/effective configuration
and asset errors, not an acknowledgment of the running daemon's current alert.

Quiet Mode's allowed-alert set, single prompts and all other stock notifications,
alert priorities, infinite repeat counts, ambient compensation, four-second
immediate escalation, and enabled/MADS selfdrive timeout windows are unchanged.
The playback loop now advances its local frame/loop counters when a block crosses
a WAV boundary; previously it could replay the same tail within a block. A
single-shot alert can clear exactly at its completed frame count. Tests cover
these fixes for stock and custom audio.

## Reproduce and test

The portable suite uses real schemas, real WAVs, actual Soundd and QuietMode
code, and fake hardware, Params, messaging, clock, and stream boundaries. It can
run without importing this release's ARM extensions or root native-test fixtures.
The scoped Actions workflow runs this same suite and lint; it does not deploy.

```sh
python -m pip install 'numpy>=2,<3' 'pycapnp==2.1.0' 'pytest>=8,<10' 'ruff==0.17.6'
python -m tools.audio.generate_alert_profiles
python -m pytest -c tools/audio/pytest.ini tools/audio/tests
ruff check selfdrive/ui/soundd.py sunnypilot/selfdrive/ui/alert_sound_profiles.py tools/audio
git diff --check
```

`profiles/manifest.json` records frame counts, digital RMS/peak, and SHA-256
checksums. Tests also check the selected audition checksums independently of
the generator and manifest. Generation targets 105% of stock whole-cycle RMS,
with peaks below 0.95 for Genesis and 0.98 for guitar (the selected guitar soft
warning peaks at about 0.955). Playback still caps gain at the stock maximum.
Equal or higher digital energy **does not prove equal perceived
loudness**. Device speaker response, in-cabin masking, human recognition,
PortAudio behavior, live messaging, and native Params remain to be validated on
the actual device. No vehicle, hardware audio, or road testing is claimed.
