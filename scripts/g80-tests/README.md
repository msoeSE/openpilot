# G80 Electrified Brake-Light Validation

## Scope

Display-only brake-light indicator for the 2023
Genesis G80 Electrified using comma four.

SunnyPilot baseline: 2026.002.002
Original G80 commit: 4694190
Experimental implementation: 7d412cf

## Automated tests

- macOS regression tests: 30/30 passed.
- Comma four regression tests: 30/30 passed.
- Native IPC tests: 3/3 passed.
- Native HUD module import: passed.

Run from the repository root:

    python3 scripts/test_g80_brake_lights.py

## Recorded CAN signal analysis

- CAN address: 0x412
- Physical receive bus: 0
- Message length: 8 bytes
- Candidate signal: bit 50
- Observed frequency: approximately 33.3 Hz
- Manual brake pedal agreement: 99.37%
  (2539 of 2555 samples).
- Signal also active during automatic braking
  and stationary brake holding.

Physical brake-light status remains unverified.

## Offline regression comparison

Identical recorded CAN inputs were replayed
through the original and experimental interfaces.

| Measurement | Original | Experimental |
|---|---:|---:|
| Updates | 132105 | 132105 |
| CAN valid | 132095 | 132095 |
| CAN timeouts | 0 | 0 |
| Brake pressed | 3328 | 3328 |
| Brake lights valid | N/A | 132104 |
| Brake lights active | N/A | 14166 |
| Mean update time (us) | 1819.49 | 1862.58 |

Both branches produced the same SHA-256 digest
for existing CarState and CarStateSP fields:

    2d480b5412d60b6fde354bd1c1dae985e75050cdc00ff90f1f221a7a8430db31

Additional mean processing time: 43.09 us.
Relative increase: 2.37%.
Additional update interval utilization: 0.43%.

## Reproducing the replay

Run the same replay script against both
checkouts, using identical route data:

    PYTHONPATH="$PWD:$PWD/opendbc_repo" \
      python3 /path/to/replay.py \
      /path/to/route-prefix --segments 22

Compare the resulting digests and counts.

The script processes recorded CAN messages
without transmitting CAN traffic.

## Limitations and remaining validation

- Physical brake-light verification pending.
- Actual HUD rendering verification pending.
- Worst-case processing latency not measured.
- Manual braking mismatches not investigated.
- Additional SunnyPilot runtime setup omitted.
- Controller execution not tested.
- Full vehicle-control safety not established.

The original installation remains unchanged.
