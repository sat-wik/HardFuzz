#!/usr/bin/env python3
"""Generate a CAN fault campaign for the frame main_multi.c sends. Prints JSON to stdout.

  python3 gen_can_sweep.py > can_sweep.json
  python3 gen_can_sweep.py --bits          # list every bit of the frame on the wire

The injector counts bits on the wire from the start of the frame, stuff bits included, and
can only turn a recessive bit (1) into a dominant one (0). So a fault is "detected" if its
window covers at least one recessive bit, and "tolerated" if every bit in it was dominant
anyway. The acknowledge bit is dominant, because the receiving node pulls it down.
"""
import json
import sys

CAN_ID = 0x555                               # same frame as firmware/src/can.h
DATA = (0xA5, 0x5A, 0x0F, 0xF0)


def crc15(bits):
    reg = 0
    for b in bits:
        feedback = b ^ (reg >> 14)
        reg = (reg << 1) & 0x7FFF
        if feedback:
            reg ^= 0x4599
    return reg


def field(name, value, width):
    return [(f"{name}.{i}" if width > 1 else name, value >> i & 1) for i in reversed(range(width))]


def wire(can_id=CAN_ID, data=DATA):
    """Every bit of the frame as (name, value), start of frame to end of frame."""
    frame = field("SOF", 0, 1) + field("ID", can_id, 11) + field("RTR", 0, 1) + field("IDE", 0, 1)
    frame += field("r0", 0, 1) + field("DLC", len(data), 4)
    for n, byte in enumerate(data):
        frame += field(f"DATA{n}", byte, 8)
    frame += field("CRC", crc15([b for _, b in frame]), 15)
    out, run = [], 0
    for name, bit in frame:                  # after 5 equal bits comes one opposite stuff bit
        run = run + 1 if out and out[-1][1] == bit else 1
        out.append((name, bit))
        if run == 5:
            out.append(("stuff", 1 - bit))
            run = 1
    return out + [("CRCDEL", 1), ("ACK", 0), ("ACKDEL", 1)] + field("EOF", 0x7F, 7)


def expect(bits, start, width):
    return "detected" if any(b for _, b in bits[start:start + width]) else "tolerated"


def main():
    bits = wire()
    if "--bits" in sys.argv[1:]:
        for i, (name, bit) in enumerate(bits):
            print(f"{i:3d}  {name:8s} {bit}")
        return
    faults = []
    # The last end-of-frame bit is left out: there the CAN rules let the receiver accept a
    # frame that the sender counts as failed.
    for width in (1, 6):
        for start in range(1, len(bits) - width):
            faults.append({"id": f"CAN-b{start}-w{width}", "protocol": "can", "bit": start, "width": width,
                           "expect": expect(bits, start, width),
                           "requirement": f"SR-CAN-{bits[start][0].split('.')[0]}"})
    json.dump({"name": "CAN corruption sweep", "target": "STM32F446 CAN1 to CAN2 vs hardfuzz_v1_top",
               "standard": "IEC 61508", "faults": faults}, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
