import math
from opendbc.can.parser import CANParser
from opendbc.car.hyundai.values import CAR, DBC
from opendbc.car import Bus

MSG = "G80_BRAKE_LAMP_COPY_CANDIDATES"
SIG = "BrakeLampCopy_Candidate"

cp = CANParser(
  DBC[CAR.GENESIS_G80_ELECTRIFIED][Bus.pt],
  [(MSG, math.nan)],
  0,
)

def check(label, packets, expected):
  cp.update(packets)
  ts = cp.ts_nanos[MSG][SIG]

  valid = (
    bool(packets)
    and ts > 0
    and 0 <= packets[-1][0] - ts <= 500_000_000
  )

  actual = bool(cp.vl[MSG][SIG]) if valid else None
  assert actual == expected, (label, actual, expected)
  print(f"PASS: {label}")

off = bytes(8)
on = bytes([0, 0, 0, 0, 0, 0, 4, 0])

check("No messages", [], None)
check("Brake lights off", [(1_000_000_000, [(1042, off, 0)])], False)
check("Brake lights on", [(1_100_000_000, [(1042, on, 0)])], True)
check("Wrong bus ignored", [(1_200_000_000, [(1042, off, 1)])], True)
check("Unrelated message", [(1_300_000_000, [(1043, off, 0)])], True)
check("Brake lights off again", [(1_400_000_000, [(1042, off, 0)])], False)
check("Stale message", [(2_000_000_000, [(1043, off, 0)])], None)
check("Fresh message restores status", [(2_100_000_000, [(1042, on, 0)])], True)
check("Empty packet list", [], None)

print("\nAll brake-light parser tests passed.")
