#!/usr/bin/env python3

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_DIR = ROOT / "scripts" / "g80-tests"

env = os.environ.copy()
env["PYTHONPATH"] = os.pathsep.join(
  filter(None, [
    str(ROOT),
    str(ROOT / "opendbc_repo"),
    env.get("PYTHONPATH"),
  ])
)

tests = [
  "test_schema.py",
  "test_can.py",
  "test_interface.py",
  "test_hud.py",
]

for test in tests:
  print(f"\n=== {test} ===", flush=True)

  subprocess.run(
    [sys.executable, str(TEST_DIR / test)],
    cwd=ROOT,
    env=env,
    check=True,
  )

print("\nAll G80 brake-light regression tests passed.")
