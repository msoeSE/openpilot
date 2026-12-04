"""Portable tests: real schemas, WAVs and soundd; fake device I/O only.

Run from the repository root:
  python -m pytest -c tools/audio/pytest.ini tools/audio/tests
The release's ARM extensions cannot run on a host Mac; this harness does not
claim to test native messaging, Params, PortAudio, or the physical speaker.
"""
import hashlib
import importlib.util
import json
import shutil
import sys
import threading
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

from cereal import car
from openpilot.sunnypilot.selfdrive.ui.alert_sound_profiles import (
  ALERT_FILES, GAIN_KEYS, PROFILE_KEY, PROFILES, SAFETY_KEY, ProfileLibrary, SoundSettings,
  boosted_volume, offroad_allowed, read_document, settings_path, write_document,
)
from openpilot.tools.audio.alert_sounds import PreviewPlayback, set_value, validate_safety, validation_receipt
from openpilot.tools.audio.generate_alert_profiles import ROOT, synthesize

AudibleAlert = car.CarControl.HUDControl.AudibleAlert


@pytest.fixture
def library():
  return ProfileLibrary(ROOT)


@pytest.mark.parametrize("profile", ["genesis", "guitar"])
@pytest.mark.parametrize("name", ALERT_FILES)
def test_original_assets(library, profile, name):
  assert not library.errors
  data = library.sound(profile, name)
  stock = library.sound("stock", name)
  assert len(data) == len(stock)
  assert np.mean(data ** 2) >= np.mean(stock ** 2)
  assert np.max(np.abs(data)) < (0.98 if profile == "guitar" else 0.95)
  assert data[0] == data[-1] == 0
  assert not np.array_equal(data, stock)
  assert not np.array_equal(data, library.sound("guitar" if profile == "genesis" else "genesis", name))
  # Committed assets are exactly reproducible from the original synthesis.
  generated = synthesize(profile, name, len(stock))
  generated *= np.sqrt(np.mean(stock.astype(float) ** 2)) * 1.05 / np.sqrt(np.mean(generated ** 2))
  np.testing.assert_array_equal(data, np.round(generated * 32768).astype("<i2").astype(np.float32) / 32768)
  manifest = json.loads((ROOT / "profiles/manifest.json").read_text())
  file = ROOT / "profiles" / profile / ALERT_FILES[name]
  assert hashlib.sha256(file.read_bytes()).hexdigest() == manifest["assets"][f"{profile}/{file.name}"]["sha256"]
  # Lock the selected audition files independently of the generator/manifest.
  selected = json.loads(Path(__file__).with_name("selected_preview_hashes.json").read_text())
  assert hashlib.sha256(file.read_bytes()).hexdigest() == selected[f"{profile}/{file.name}"]


def test_retired_profile_is_removed_and_falls_back(library):
  assert PROFILES == ("stock", "genesis", "guitar")
  assert {p.name for p in (ROOT / "profiles").iterdir() if p.is_dir()} == {"genesis", "guitar"}
  assert "minimalist" not in library.fingerprints
  settings = SoundSettings.parse({PROFILE_KEY: "minimalist", SAFETY_KEY: "minimalist", "validatedSafety": "old-token"}, library.fingerprints)
  assert settings.profile == settings.safety_profile == "stock"
  with pytest.raises(ValueError):
    set_value({}, PROFILE_KEY, "minimalist")
  with pytest.raises(ValueError):
    synthesize("minimalist", "promptRepeat", 72299)


@pytest.mark.parametrize("damage", ["missing", "truncated", "silent", "wrong-format", "wrong-duration"])
def test_bad_asset_falls_back(tmp_path, damage):
  import wave
  root = tmp_path / "sounds"
  shutil.copytree(ROOT, root)
  path = root / "profiles/genesis/warning_immediate.wav"
  if damage == "missing":
    path.unlink()
  elif damage == "truncated":
    path.write_bytes(path.read_bytes()[:-100])
  else:
    with wave.open(str(path), "wb") as wav:
      wav.setparams((1, 2, 44100 if damage == "wrong-format" else 48000, 0, "NONE", "not compressed"))
      wav.writeframes(bytes(34131 * 2 if damage != "wrong-duration" else 100))
  lib = ProfileLibrary(root)
  assert lib.errors
  assert "genesis" not in lib.fingerprints
  np.testing.assert_array_equal(lib.sound("genesis", "warningImmediate"), lib.sound("stock", "warningImmediate"))
  assert SoundSettings.parse({SAFETY_KEY: "genesis", "validatedSafety": "bogus"}, lib.fingerprints).safety_profile == "stock"


@pytest.mark.parametrize("gain,expected", [(0, 1), (-20, 1), (1.1, 1.1), (20, 1.15), (float("nan"), 1),
                                            (float("inf"), 1), ("0.5", 1), (None, 1), (True, 1), (10**400, 1.15)])
def test_volume_bounds(gain, expected):
  settings = SoundSettings.parse(dict.fromkeys(GAIN_KEYS.values(), gain), {})
  assert set(settings.gains.values()) == {expected}
  for base in [0.067, 0.1, 0.25, 0.9, 1.0]:
    assert base <= boosted_volume(base, expected, 1.0) <= 1.0


@pytest.mark.parametrize("value", ["bad", [], {}, None, 12])
def test_invalid_profile(value, library):
  settings = SoundSettings.parse({PROFILE_KEY: value, SAFETY_KEY: value}, library.fingerprints)
  assert settings.profile == settings.safety_profile == "stock"


def test_persistence_and_reset(tmp_path, library):
  path = settings_path(SimpleNamespace(get_param_path=lambda: str(tmp_path / "params/d")))
  assert path == tmp_path / "params/alert_sound_profiles/d.json"
  assert read_document(path) == {}
  write_document(path, {PROFILE_KEY: "genesis"})
  assert SoundSettings.parse(read_document(path), library.fingerprints).profile == "genesis"
  write_document(path, {})
  assert SoundSettings.parse(read_document(path), library.fingerprints).profile == "stock"
  for raw in [b"{", b"[]", b'{"version":99}', b"x" * 17000, b"\xff", b"[" * 2000]:
    path.write_bytes(raw)
    assert read_document(path) == {}


def test_atomic_reader_during_writes(tmp_path):
  path = tmp_path / "settings.json"
  write_document(path, {PROFILE_KEY: "stock"})
  failures = []

  def writer():
    for i in range(40):
      write_document(path, {PROFILE_KEY: "genesis" if i % 2 else "stock"})

  thread = threading.Thread(target=writer)
  thread.start()
  while thread.is_alive():
    if read_document(path).get(PROFILE_KEY) not in ("stock", "genesis"):
      failures.append(True)
  thread.join()
  assert not failures


def test_cli_rejects_reductions_and_unvalidated_safety():
  for value in ["0", "0.99", "1.16", "nan", "inf", "oops"]:
    with pytest.raises(ValueError):
      set_value({}, GAIN_KEYS["warningImmediate"], value)
  with pytest.raises(ValueError):
    set_value({}, SAFETY_KEY, "genesis")
  assert set_value({}, PROFILE_KEY, "genesis") == {PROFILE_KEY: "genesis"}
  assert set_value({SAFETY_KEY: "genesis", "validatedSafety": "x"}, SAFETY_KEY, "stock") == {SAFETY_KEY: "stock"}


def test_safety_validation(library):
  receipt = validation_receipt(library, "genesis", 100, "boot")
  document = validate_safety({}, receipt, library, "genesis", 101, "boot")
  assert SoundSettings.parse(document, library.fingerprints).safety_profile == "genesis"
  assert SoundSettings.parse({PROFILE_KEY: "genesis"}, library.fingerprints).safety_profile == "stock"
  for profile, now, boot in [("guitar", 101, "boot"), ("genesis", 701, "boot"), ("genesis", 99, "boot"), ("genesis", 101, "new")]:
    with pytest.raises(ValueError):
      validate_safety({}, receipt, library, profile, now, boot)
  assert SoundSettings.parse(document, {"genesis": "changed-assets"}).safety_profile == "stock"


class FakeSM(dict):
  def __init__(self):
    super().__init__(deviceState=SimpleNamespace(started=False),
                     pandaStates=[SimpleNamespace(ignitionLine=False, ignitionCan=False)],
                     selfdriveState=SimpleNamespace(enabled=False, alertSound=SimpleNamespace(raw=0)),
                     selfdriveStateSP=SimpleNamespace(mads=SimpleNamespace(enabled=False)))
    self.recv_time = dict.fromkeys(self, 100)
    self.alive = dict.fromkeys(self, True)
    self.valid = dict.fromkeys(self, True)
    self.updated = dict.fromkeys(self, False)


class FakeParams:
  def __init__(self, path):
    self.path = path
    self.values = {"IsOffroad": True}

  def get_param_path(self):
    return str(self.path / "params/d")

  def get_bool(self, key):
    return self.values.get(key, False)


@pytest.mark.parametrize("block", ["IsOffroad", "IsOnroad", "IsEngaged", "IsDriverViewEnabled", "started", "ignitionLine", "ignitionCan",
                                  "stale", "invalid", "dead", "no-panda", "future"])
def test_offroad_guard(tmp_path, block):
  params, sm = FakeParams(tmp_path), FakeSM()
  assert offroad_allowed(params, sm, 100.1)
  if block.startswith("Is"):
    params.values[block] = block != "IsOffroad"
  elif block == "started":
    sm["deviceState"].started = True
  elif block.startswith("ignition"):
    setattr(sm["pandaStates"][0], block, True)
  elif block in ("stale", "future"):
    sm.recv_time["pandaStates"] = 97 if block == "stale" else 102
  elif block == "invalid":
    sm.valid["deviceState"] = False
  elif block == "dead":
    sm.alive["pandaStates"] = False
  else:
    sm["pandaStates"] = []
  assert not offroad_allowed(params, sm, 100.1)


def test_preview_lease_and_completion():
  playback = PreviewPlayback(np.ones(20, dtype=np.float32))
  playback.allowed_until = 100.15
  assert np.all(playback.read(10, 100) == 1)
  assert np.all(playback.read(10, 100.2) == 0)
  assert playback.aborted and playback.position == 10
  other = PreviewPlayback(np.ones(5, dtype=np.float32))
  other.allowed_until = 1
  np.testing.assert_array_equal(other.read(10, 0), [1] * 5 + [0] * 5)
  assert other.position == 5


@pytest.fixture
def soundd(monkeypatch, tmp_path):
  """Load actual soundd/QuietMode using real schemas, with device services faked."""
  params = FakeParams(tmp_path)
  clock = [100.0]
  overrides = {
    "cereal.messaging": {},
    "openpilot.common.params": {"Params": lambda: params},
    "openpilot.common.realtime": {"Ratekeeper": None},
    "openpilot.common.utils": {"retry": lambda **kw: lambda fn: fn},
    "openpilot.common.swaglog": {"cloudlog": SimpleNamespace(warning=lambda *a: None, info=lambda *a: None)},
    "openpilot.system.micd": {"SAMPLE_RATE": 16000, "FFT_SAMPLES": 1600},
    "openpilot.system.hardware": {"HARDWARE": SimpleNamespace(get_device_type=lambda: "tizi")},
  }
  for name, attrs in overrides.items():
    module = ModuleType(name)
    module.__dict__.update(attrs)
    monkeypatch.setitem(sys.modules, name, module)
  # Import QuietMode anew so its Params binding never leaks across fixtures.
  monkeypatch.delitem(sys.modules, "openpilot.sunnypilot.selfdrive.ui.quiet_mode", raising=False)
  spec = importlib.util.spec_from_file_location("soundd_under_test", ROOT.parents[1] / "ui/soundd.py")
  module = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(module)
  monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
  s = module.Soundd()
  yield module, s, params, clock
  sys.modules.pop("openpilot.sunnypilot.selfdrive.ui.quiet_mode", None)


def test_stock_defaults_and_quiet_selection(soundd):
  module, s, params, clock = soundd
  for alert in module.sound_list:
    np.testing.assert_array_equal(s.loaded_sounds[alert], s.stock_sounds[alert])
  params.values["QuietMode"] = True
  for _ in range(50):
    s.load_param()
  for name in ALERT_FILES:
    assert s.should_play_sound(getattr(AudibleAlert, name))
  for alert in [AudibleAlert.none, AudibleAlert.engage, AudibleAlert.prompt, module.AudibleAlertSP.promptSingleLow]:
    assert not s.should_play_sound(alert)


@pytest.mark.parametrize("profile", ["stock", "genesis", "guitar"])
@pytest.mark.parametrize("name", ALERT_FILES)
def test_exact_repetition_across_buffer_boundaries(soundd, profile, name):
  module, s, params, clock = soundd
  document = {PROFILE_KEY: profile, SAFETY_KEY: profile, "validatedSafety": s.profile_library.fingerprints.get(profile)}
  write_document(s.profile_path, document)
  clock[0] += 1
  s.reload_sound_settings()
  s.update_alert(getattr(AudibleAlert, name))
  data = s.loaded_sounds[s.current_alert]
  s.current_volume = 1.0
  chunks = [s.get_sound_data(n) for n in [4096, len(data) * 2 + 17, 8192]]
  output = np.concatenate(chunks)
  np.testing.assert_array_equal(output, np.resize(data, len(output)))
  assert s.current_sound_frame == len(output)


def test_one_shot_ends_and_can_clear(soundd):
  module, s, params, clock = soundd
  s.update_alert(AudibleAlert.engage)
  data = s.loaded_sounds[s.current_alert]
  s.current_volume = 1
  output = s.get_sound_data(len(data) + 20)
  np.testing.assert_array_equal(output, np.concatenate([data, np.zeros(20)]))
  s.update_alert(AudibleAlert.none)
  assert s.current_alert == AudibleAlert.none


def test_live_reload_never_changes_playing_alert(soundd):
  module, s, params, clock = soundd
  s.update_alert(AudibleAlert.promptRepeat)
  s.get_sound_data(100)
  stock = s.loaded_sounds[s.current_alert]
  write_document(s.profile_path, {PROFILE_KEY: "genesis", GAIN_KEYS["promptRepeat"]: 1.15})
  clock[0] += 1
  s.reload_sound_settings()
  s.update_alert(AudibleAlert.promptRepeat)
  assert s.loaded_sounds[s.current_alert] is stock
  assert s.current_sound_frame == 100
  assert s.active_settings.profile == "stock"
  s.update_alert(AudibleAlert.promptDistracted)
  assert s.active_settings.profile == "genesis"
  assert s.current_sound_frame == 0
  s.update_alert(AudibleAlert.warningImmediate)
  np.testing.assert_array_equal(s.loaded_sounds[s.current_alert], s.stock_sounds[s.current_alert])
  # Deleted or corrupt settings revert to stock at the next alert boundary.
  s.profile_path.write_text("{")
  clock[0] += 1
  s.reload_sound_settings()
  s.update_alert(AudibleAlert.warningSoft)
  assert s.active_settings.profile == "stock"


def test_ambient_compensation_is_unchanged(soundd):
  module, s, params, clock = soundd
  for db in [-100, 24, 30, 40, 50, 60, 100]:
    volume = ((db - module.AMBIENT_DB) / module.DB_SCALE) * (module.MAX_VOLUME - module.MIN_VOLUME) + module.MIN_VOLUME
    expected = module.VOLUME_BASE ** (np.clip(volume, module.MIN_VOLUME, module.MAX_VOLUME) - 1)
    assert s.calculate_volume(db) == expected


@pytest.mark.parametrize("enabled,mads,expected", [(True, False, True), (False, True, True), (False, False, False)])
def test_timeout_windows_and_escalation_trigger(soundd, enabled, mads, expected):
  module, s, params, clock = soundd
  sm = FakeSM()
  sm["selfdriveState"].enabled = enabled
  sm["selfdriveStateSP"].mads.enabled = mads
  for elapsed in [0, 5, 5.01, 14.99, 15, 20]:
    clock[0] = 100 + elapsed
    assert module.check_selfdrive_timeout_alert(sm) == (expected and 5 < elapsed < 15)
  clock[0] = 106
  s.get_audible_alert(sm)
  assert (s.current_alert == AudibleAlert.warningImmediate) == expected
  if expected:
    assert s.ramp_start_time == 106
    s.get_sound_data(48000)
    clock[0] = 116
    s.get_audible_alert(sm)
    assert s.current_alert == AudibleAlert.none


def test_actual_main_loop_ramp_reaches_stock_max(soundd, monkeypatch):
  module, s, params, clock = soundd
  sm = FakeSM()
  sm.updated["soundPressure"] = False
  sm.updated["selfdriveState"] = True
  sm["selfdriveState"].alertSound.raw = AudibleAlert.warningImmediate
  sm.update = lambda timeout: None
  stream = SimpleNamespace(active=True, samplerate=48000, channels=1, dtype="float32", device=0, blocksize=4096)
  volumes = []

  class StopLoop(Exception):
    pass

  class Stream:
    def __enter__(self):
      return stream

    def __exit__(self, *args):
      pass

  class Ratekeeper:
    def __init__(self, rate):
      assert rate == 20

    def keep_time(self):
      volumes.append(s.current_volume)
      clock[0] += 1
      if len(volumes) == 6:
        raise StopLoop

  monkeypatch.setitem(sys.modules, "sounddevice", ModuleType("sounddevice"))
  monkeypatch.setattr(module.messaging, "SubMaster", lambda services: sm, raising=False)
  monkeypatch.setattr(module, "Ratekeeper", Ratekeeper)
  monkeypatch.setattr(s, "get_stream", lambda sd: Stream())
  s.current_volume = 0.2
  with pytest.raises(StopLoop):
    s.soundd_thread()
  np.testing.assert_allclose(volumes, [0.2, 0.4, 0.6, 0.8, 1.0, 1.0])
  assert s.ramp_start_time == 100  # Repeated messages do not restart escalation.


@pytest.mark.parametrize("failure", [None, "ignition", "underflow", "stalled-monitor"])
def test_preview_actual_callback_and_abort(soundd, monkeypatch, failure):
  from openpilot.tools.audio import alert_sounds as cli
  module, s, params, clock = soundd
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.soundd", module)
  captured = []

  class CallbackStop(Exception):
    pass

  class CallbackAbort(Exception):
    pass

  class Stream:
    def __init__(self, **kwargs):
      self.callback = kwargs["callback"]
      self.active = True

    def __enter__(self):
      return self

    def __exit__(self, *args):
      self.active = False

    def abort(self):
      self.active = False

  stream = None

  def output_stream(**kwargs):
    nonlocal stream
    stream = Stream(**kwargs)
    return stream

  def sleep(seconds):
    clock[0] += 0.2 if failure == "stalled-monitor" else seconds
    output = np.empty((960, 1), dtype=np.float32)
    try:
      stream.callback(output, 960, None, failure == "underflow")
    except (CallbackStop, CallbackAbort):
      stream.active = False
    captured.append(output[:, 0].copy())

  def allowed():
    return failure != "ignition" or not captured

  def require():
    if not allowed():
      raise RuntimeError("ignition on")

  sd = ModuleType("sounddevice")
  sd.OutputStream, sd.CallbackStop, sd.CallbackAbort = output_stream, CallbackStop, CallbackAbort
  monkeypatch.setitem(sys.modules, "sounddevice", sd)
  monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
  guard = SimpleNamespace(wait_ready=require, require=require, allowed=allowed)
  settings = SoundSettings(gains={"warningImmediate": 1.15})
  if failure:
    with pytest.raises(RuntimeError):
      cli.preview(s.profile_library, "genesis", "warningImmediate", settings, guard)
    assert len(captured) < 300
    if failure in ("underflow", "stalled-monitor"):
      assert np.all(captured[-1] == 0)
  else:
    cli.preview(s.profile_library, "genesis", "warningImmediate", settings, guard)
    output = np.concatenate(captured)
    assert len(output) == 48000 * 6
    data = s.profile_library.sound("genesis", "warningImmediate")
    expected_volume = np.interp(np.arange(len(output)) / 48000, [0, 4], [0.1, 1.0])
    np.testing.assert_array_equal(output, (np.resize(data, len(output)) * expected_volume).astype(np.float32))


def test_cli_end_to_end_selection_and_reset(soundd, monkeypatch):
  from openpilot.tools.audio import alert_sounds as cli
  module, s, params, clock = soundd

  def run(*args):
    monkeypatch.setattr(sys, "argv", ["alert_sounds", *args])
    cli.main()

  run("set", PROFILE_KEY, "guitar")
  assert read_document(s.profile_path)[PROFILE_KEY] == "guitar"
  assert SoundSettings.parse(read_document(s.profile_path), s.profile_library.fingerprints).safety_profile == "stock"
  with pytest.raises(ValueError):
    run("set", SAFETY_KEY, "guitar")
  receipt_path = s.profile_path.with_suffix(".preview.json")
  monkeypatch.setattr(cli, "OffroadGuard", lambda params: SimpleNamespace(wait_ready=lambda: None, require=lambda: None))
  monkeypatch.setattr(cli, "boot_id", lambda: "test-boot")
  monkeypatch.setattr(cli, "preview", lambda *args: None)
  run("preview", "guitar", "warningImmediate", "--parked")
  assert read_document(receipt_path)
  assert SoundSettings.parse(read_document(s.profile_path), s.profile_library.fingerprints).safety_profile == "stock"
  run("validate-safety", "guitar", "--parked", "--confirm-audible")
  assert not receipt_path.exists()
  assert SoundSettings.parse(read_document(s.profile_path), s.profile_library.fingerprints).safety_profile == "guitar"
  run("reset")
  settings = SoundSettings.parse(read_document(s.profile_path), s.profile_library.fingerprints)
  assert settings.profile == settings.safety_profile == "stock"
  assert set(settings.gains.values()) == {1.0}


def test_cli_failed_preview_revokes_receipt(soundd, monkeypatch):
  from openpilot.tools.audio import alert_sounds as cli
  module, s, params, clock = soundd
  receipt_path = s.profile_path.with_suffix(".preview.json")
  write_document(receipt_path, {"previous": "receipt"})
  monkeypatch.setattr(sys, "argv", ["alert_sounds", "preview", "genesis", "warningImmediate", "--parked"])
  monkeypatch.setattr(cli, "OffroadGuard", lambda params: None)

  def failed(*args):
    raise RuntimeError("interrupted")

  monkeypatch.setattr(cli, "preview", failed)
  with pytest.raises(RuntimeError):
    cli.main()
  assert not receipt_path.exists()
  assert read_document(s.profile_path) == {}
