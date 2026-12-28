#!/usr/bin/env python3
"""Compare host/campaigns/can.json and can_sweep.json with the simulated CAN bus.

  python3 sim/check_can_campaigns.py build/sim/can_sweep.txt     (make sim-can-sweep does it)

The input is the +SWEEP output of tb_can_campaign.v. Its two CAN nodes know nothing about
the campaign files, so this checks the expected verdicts against a second opinion.
"""
import json
import os
import sys

CAMPAIGNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "host", "campaigns")


def verdict(tx, rx):
    """RESULT code for one simulated outcome, by the rules of can_verdict() in firmware/src/can.h."""
    if tx == "bit_dom" or rx == "bit" or (tx == "ack" and rx in ("none", "form")):
        return "E"
    if tx == "ok":
        return {"ok": "0", "none": "E"}.get(rx, "1")
    return "1"


with open(sys.argv[1]) as f:
    text = f.read()
sim = {}
for line in text.splitlines():
    if line.startswith("CASE,"):
        _, bit, width, tx, rx, _ = line.split(",")
        sim[int(bit), int(width)] = (tx, rx)

errors = 0 if "ALL TESTS PASSED" in text else 1
if errors:
    print("FAIL: the simulation itself did not pass")
for name in ("can.json", "can_sweep.json"):
    with open(os.path.join(CAMPAIGNS, name)) as f:
        faults = json.load(f)["faults"]
    bad = 0
    for x in faults:
        got = sim.get((x["bit"], x["width"]))
        want = {"detected": "1", "tolerated": "0"}[x["expect"]]
        if got is None or verdict(*got) != want:
            print(f"  {x['id']}: expects {x['expect']}, simulated {got}")
            bad += 1
    print(f"{'FAIL' if bad else 'PASS'}: {name}: {len(faults) - bad} of {len(faults)} verdicts match the simulated bus")
    errors += bad
print("ALL TESTS PASSED" if not errors else f"{errors} TEST(S) FAILED")
sys.exit(1 if errors else 0)
