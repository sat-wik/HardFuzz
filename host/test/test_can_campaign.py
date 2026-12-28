#!/usr/bin/env python3
"""Checks the CAN campaign files against the frame that firmware/src/can.h sends."""
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGNS = os.path.join(HERE, "..", "campaigns")
sys.path.insert(0, CAMPAIGNS)
import gen_can_sweep as gen  # noqa: E402

errors = 0


def check(cond, what):
    global errors
    print(f"{'PASS' if cond else 'FAIL'}: {what}")
    errors += not cond


with open(os.path.join(HERE, "..", "..", "firmware", "src", "can.h")) as f:
    source = f.read()
define = {k: int(v, 0) for k, v in re.findall(r"#define (CAN_ID|CAN_DLC|CAN_DATA)\s+(\w+?)u\b", source)}
check(define == {"CAN_ID": gen.CAN_ID, "CAN_DLC": len(gen.DATA),
                 "CAN_DATA": int.from_bytes(bytes(gen.DATA), "little")},
      "generator and firmware describe the same CAN frame")

# CRC-15/CAN check value from the published CRC catalogue: "123456789" -> 0x059E
check(gen.crc15([b >> i & 1 for b in b"123456789" for i in reversed(range(8))]) == 0x059E, "CRC-15 check value")

bits = gen.wire()
names = [n for n, _ in bits]
unstuffed = [b for n, b in bits[:names.index("CRCDEL")] if n != "stuff"]
check(gen.crc15(unstuffed) == 0, "CRC over the whole frame including its CRC is zero")
values = "".join(str(b) for _, b in bits[:names.index("CRCDEL")])
check("000000" not in values and "111111" not in values, "never six equal bits before the CRC delimiter")

with open(os.path.join(CAMPAIGNS, "can.json")) as f:
    smoke = json.load(f)["faults"]
wrong = [x["id"] for x in smoke if x["expect"] != gen.expect(bits, x["bit"], x["width"])]
check(not wrong, f"can.json: every expected verdict follows from the frame {wrong or ''}".rstrip())
aims = {"CAN-id": "ID", "CAN-data": "DATA0", "CAN-stuff-bit": "stuff", "CAN-crc": "CRC", "CAN-crc-delim": "CRCDEL",
        "CAN-ack": "ACK", "CAN-ack-delim": "ACKDEL", "CAN-eof": "EOF", "CAN-baseline": "IDE"}
at = {x["id"]: names[x["bit"]].split(".")[0] for x in smoke}
check(all(at[k] == v for k, v in aims.items()), "can.json: every scenario hits the field it is named after")

fresh = subprocess.run([sys.executable, os.path.join(CAMPAIGNS, "gen_can_sweep.py")], capture_output=True, text=True).stdout
with open(os.path.join(CAMPAIGNS, "can_sweep.json")) as f:
    check(f.read() == fresh, "can_sweep.json is up to date with its generator")

print(f"\n{errors} TEST(S) FAILED" if errors else "\nALL TESTS PASSED")
sys.exit(1 if errors else 0)
