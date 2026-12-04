from dataclasses import fields, is_dataclass, asdict
from collections import Counter
from hashlib import sha256
from time import perf_counter_ns
import json
import argparse

from tools.lib.logreader import LogReader
from opendbc.car import structs
from opendbc.car.car_helpers import interfaces

parser = argparse.ArgumentParser(
    description="Offline CAN receive-path regression test"
)
parser.add_argument("route", help="Recorded route path prefix")
parser.add_argument("--segments", type=int, required=True)
args = parser.parse_args()
root = args.route

def populate(obj, data):
    for f in fields(obj):
        if f.name not in data:
            continue
        current = getattr(obj, f.name)
        value = data[f.name]
        if is_dataclass(current):
            populate(current, value)
        else:
            setattr(obj, f.name, value)
    return obj

cp = cp_sp = None

for m in LogReader(root + "--0/rlog.zst"):
    if m.which() == "carParams" and cp is None:
        cp = m.carParams.as_builder()
    elif m.which() == "carParamsSP" and cp_sp is None:
        cp_sp = populate(
            structs.CarParamsSP(),
            m.carParamsSP.to_dict()
        )
    if cp is not None and cp_sp is not None:
        break

assert cp is not None and cp_sp is not None
ci = interfaces[cp.carFingerprint](cp, cp_sp)

total = Counter()
elapsed = 0
digest = sha256()

for seg in range(args.segments):
    counts = Counter()
    for m in LogReader(root + f"--{seg}/rlog.zst"):
        if m.which() != "can":
            continue

        packets = [(m.logMonoTime, [
            (c.address, bytes(c.dat), c.src)
            for c in m.can
        ])]

        start = perf_counter_ns()
        cs, cs_sp = ci.update(packets)
        elapsed += perf_counter_ns() - start

        state = cs.to_dict()
        state.pop("brakeLights", None)
        state.pop("brakeLightsValid", None)

        record = json.dumps(
            [state, asdict(cs_sp)],
            sort_keys=True,
            default=str
        )
        digest.update(record.encode() + b"\n")

        counts["updates"] += 1
        counts["canValid"] += int(cs.canValid)
        counts["canTimeout"] += int(cs.canTimeout)
        counts["brakePressed"] += int(cs.brakePressed)

        if hasattr(cs, "brakeLightsValid"):
            counts["brakeLightsValid"] += int(cs.brakeLightsValid)
            counts["brakeLights"] += int(cs.brakeLights)

    total.update(counts)
    print("Segment", seg, dict(counts), flush=True)

print("TOTAL:", dict(total))
print("DIGEST:", digest.hexdigest())
print("Mean update time (us):",
      round(elapsed / total["updates"] / 1000, 2))
