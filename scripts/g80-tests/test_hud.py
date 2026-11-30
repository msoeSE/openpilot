import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

path = Path("selfdrive/ui/mici/onroad/hud_renderer.py")
tree = ast.parse(path.read_text())

# Extract the actual method from the source file.
method = next(
  node for node in ast.walk(tree)
  if isinstance(node, ast.FunctionDef)
  and node.name == "_draw_brake_lamp"
)

rl = SimpleNamespace(
  Rectangle=object,
  Color=lambda *args: args,
  BLACK=(0, 0, 0, 255),
  draw_circle=Mock(),
)

CAR = SimpleNamespace(
  GENESIS_G80_ELECTRIFIED="G80"
)

ui_state = SimpleNamespace(started_frame=100)

env = dict(rl=rl, CAR=CAR, ui_state=ui_state)
module = ast.Module(body=[method], type_ignores=[])
exec(compile(module, str(path), "exec"), env)
draw = env["_draw_brake_lamp"]

rect = SimpleNamespace(x=0, y=0, width=1000)

class SM(dict):
  pass

sm = SM(carState=SimpleNamespace(
  brakeLightsValid=True,
  brakeLights=False,
))

sm.recv_frame = {"carState": 100}
sm.alive = {"carState": True}
sm.valid = {"carState": True}

ui_state.sm = sm
ui_state.CP = SimpleNamespace(carFingerprint="G80")

RED = (255, 0, 0, 255)
GRAY = (90, 90, 90, 200)
AMBER = (234, 179, 8, 255)

def check(label, expected):
  rl.draw_circle.reset_mock()
  draw(None, rect)

  if expected is None:
    rl.draw_circle.assert_not_called()
  else:
    assert rl.draw_circle.call_count == 2
    calls = rl.draw_circle.call_args_list
    assert calls[0].args == (970, 30, 11, rl.BLACK)
    assert calls[1].args == (970, 30, 9, expected)

  print(f"PASS: {label}")

check("Brake lights off", GRAY)

sm["carState"].brakeLights = True
check("Brake lights on", RED)

sm["carState"].brakeLightsValid = False
check("Unavailable brake lamp signal", AMBER)
sm["carState"].brakeLightsValid = True

sm.alive["carState"] = False
check("CarState not alive", AMBER)
sm.alive["carState"] = True

sm.valid["carState"] = False
check("Invalid CarState", AMBER)
sm.valid["carState"] = True

sm.recv_frame["carState"] = 99
check("CarState predates driving session", AMBER)
sm.recv_frame["carState"] = 100

ui_state.CP = None
check("No vehicle identified", None)

ui_state.CP = SimpleNamespace(carFingerprint="OTHER")
check("Other vehicle unaffected", None)

print("\nAll HUD rendering logic tests passed.")
