from types import SimpleNamespace
from unittest.mock import patch, Mock
from opendbc.car import structs
from opendbc.car.hyundai.values import CAR
from opendbc.car.hyundai.interface import CarInterface
from opendbc.car.interfaces import CarInterfaceBase

MODULE = "opendbc.car.hyundai.interface"

def make_interface(candidate):
  CP = SimpleNamespace(carFingerprint=candidate)
  return CarInterface(CP, None)

def normal_update(packets):
  cs = structs.CarState()
  cs.canValid = True
  cs.canTimeout = False
  cs.brakePressed = True
  return cs, structs.CarStateSP()

def check_state(cs, valid, lights):
  assert cs.brakeLightsValid == valid
  assert cs.brakeLights == lights
  assert cs.canValid
  assert not cs.canTimeout
  assert cs.brakePressed

with patch.object(CarInterfaceBase, "__init__", return_value=None), \
     patch.object(CarInterfaceBase, "update", side_effect=normal_update):

  ci = make_interface(CAR.GENESIS_G80_ELECTRIFIED)
  assert ci._brake_lamp_cp is not None
  print("PASS: G80 parser initialization")

  other = next(c for c in CAR if c != CAR.GENESIS_G80_ELECTRIFIED)
  other_ci = make_interface(other)
  assert other_ci._brake_lamp_cp is None
  cs, _ = other_ci.update([])
  check_state(cs, False, False)
  print("PASS: Other vehicle unaffected")

  on = bytes([0, 0, 0, 0, 0, 0, 4, 0])
  off = bytes(8)

  cs, _ = ci.update([(1_000_000_000, [(1042, on, 0)])])
  check_state(cs, True, True)
  print("PASS: Interface reports brake lights on")

  cs, _ = ci.update([(1_100_000_000, [(1042, off, 0)])])
  check_state(cs, True, False)
  print("PASS: Interface reports brake lights off")

  cs, _ = ci.update([(2_000_000_000, [(1043, off, 0)])])
  check_state(cs, False, False)
  print("PASS: Stale data invalidated")

  cs, _ = ci.update([])
  check_state(cs, False, False)
  print("PASS: Empty packet list")

  with patch(MODULE + ".CANParser", side_effect=RuntimeError("test")), \
       patch(MODULE + ".carlog.exception") as logger:
    failed_ci = make_interface(CAR.GENESIS_G80_ELECTRIFIED)
    assert failed_ci._brake_lamp_cp is None
    logger.assert_called_once()
    cs, _ = failed_ci.update([])
    check_state(cs, False, False)
    print("PASS: Parser initialization failure isolated")

  ci._brake_lamp_cp = Mock()
  ci._brake_lamp_cp.update.side_effect = RuntimeError("test")

  with patch(MODULE + ".carlog.exception") as logger:
    cs, _ = ci.update([])
    check_state(cs, False, False)
    assert ci._brake_lamp_cp is None
    logger.assert_called_once()
    print("PASS: Parser update failure isolated")

    cs, _ = ci.update([])
    check_state(cs, False, False)
    logger.assert_called_once()
    print("PASS: Failed parser remains disabled")

  with patch.object(CarInterfaceBase, "update",
                    side_effect=RuntimeError("normal failure")):
    try:
      ci.update([])
    except RuntimeError as e:
      assert str(e) == "normal failure"
      print("PASS: Standard update exceptions propagate")
    else:
      raise AssertionError("Standard exception suppressed")

print("\nAll interface integration tests passed.")
