#!/usr/bin/env python3
"""Runs the real `hardfuzz run ... --arm-port --dut-port` against a simulated FPGA and target.

  python3 test/test_live.py build/hardfuzz     (make test does it)

Both serial ports are pseudo-terminals. The FPGA side speaks the ctrl_regs protocol of
rtl/ctrl/ctrl_regs.v, the target side answers like firmware/src/main_multi.c.
"""
import csv
import json
import os
import pty
import select
import subprocess
import sys
import tempfile
import threading
import time
import tty

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGNS = os.path.join(HERE, "..", "campaigns")
errors = 0


def check(cond, what):
    global errors
    print(f"{'PASS' if cond else 'FAIL'}: {what}")
    errors += not cond


class Bench:
    def __init__(self, fpga=True, wired=True, answers=True, stale=False):
        self.fpga, self.wired, self.answers = fpga, wired, answers
        self.reg, self.injected, self.cmd, self.mode = [0] * 8, 0, b"", ord("S")
        self.arm, arm_s = pty.openpty()
        self.dut, dut_s = pty.openpty()
        for fd in (arm_s, dut_s):
            tty.setraw(fd)
        self.slaves = (arm_s, dut_s)                    # kept open, so the settings stay
        self.ports = os.ttyname(arm_s), os.ttyname(dut_s)
        if stale:                                       # the button was pressed before the run
            os.write(self.dut, b"RESULT 0 left over\r\n")

    def on_fpga(self, data):
        for byte in data:
            self.cmd += bytes([byte])
            if self.cmd[0] not in b"WR":
                self.cmd = b""
            elif self.cmd[0] == ord("W") and len(self.cmd) == 3:
                if self.cmd[1] < 8:
                    self.reg[self.cmd[1]] = self.cmd[2]
                self.cmd = b""
            elif self.cmd[0] == ord("R") and len(self.cmd) == 2:
                a, count_at = self.cmd[1], {0: 0x82, 1: 0x81, 2: 0x80}[self.reg[4]]
                os.write(self.arm, bytes([self.reg[a] if a < 8 else self.injected & 255 if a == count_at else 0]))
                self.cmd = b""

    def on_dut(self, data):
        for byte in data:
            if byte != ord("R"):
                self.mode = byte
                continue
            proto = {ord("S"): 0, ord("I"): 1, ord("C"): 2}[self.mode]
            hit = self.wired and self.reg[0] & 1 and self.reg[4] == proto
            self.injected += bool(hit)
            seen = hit and not (proto == 1 and self.reg[2] + 256 * self.reg[3] < 1800)
            if self.answers:
                os.write(self.dut, b"table\r\nRESULT 1 fault seen\r\n" if seen else b"table\r\nRESULT 0 clean\r\n")

    def run(self, tool, campaign):
        done = threading.Event()

        def serve():
            while not done.is_set():
                for fd in select.select([self.arm, self.dut], [], [], 0.05)[0]:
                    data = os.read(fd, 256)
                    if fd == self.dut:
                        self.on_dut(data)
                    elif self.fpga:
                        self.on_fpga(data)

        t = threading.Thread(target=serve)
        t.start()
        with tempfile.TemporaryDirectory() as tmp:
            j, c = os.path.join(tmp, "r.json"), os.path.join(tmp, "r.csv")
            try:
                p = subprocess.run([tool, "run", os.path.join(CAMPAIGNS, campaign), "--arm-port", self.ports[0],
                                    "--dut-port", self.ports[1], "--json", j, "--csv", c],
                                   capture_output=True, text=True, timeout=120)
            finally:
                done.set()
                t.join()
                for fd in (self.arm, self.dut, *self.slaves):
                    os.close(fd)
            with open(j) as f:
                self.report = json.load(f)
            with open(c) as f:
                self.csv = list(csv.DictReader(f))
        return p.returncode, self.report["results"]


tool = os.path.abspath(sys.argv[1])
passed = lambda rows: sum(r["verdict"] == "PASS" for r in rows)

b = Bench()
rc, rows = b.run(tool, "multi.json")
check(rc == 0 and len(rows) == 7 and passed(rows) == 7, "live run of multi.json: 7 of 7 pass, exit code 0")
check(b.reg[0] == 0, "and the injector is disarmed at the end")
check(len(b.report["coverage"]) == 6, "and its 6 different faults are covered")

b = Bench(stale=True)
rc, rows = b.run(tool, "multi.json")
check(rc == 0 and passed(rows) == 7, "an old answer from the target does not count for the first scenario")

b = Bench(fpga=False)
rc, rows = b.run(tool, "i2c.json")
check(rc == 1 and rows and passed(rows) == 0, "FPGA does not answer: nothing passes, exit code 1")
check(all(r["observed"] == "test did not run: the FPGA did not confirm the fault" for r in rows), "and the report says why")
check(all(r["fault_observed"] is None for r in rows) and all(r["fault_observed"] == "" for r in b.csv),
      "and it claims nothing about the target, in JSON and in CSV")
check(b.report["coverage"] == [], "and no coverage")

start = time.monotonic()
rc, rows = Bench(answers=False).run(tool, "i2c.json")
check(rc == 1 and passed(rows) == 0 and time.monotonic() - start < 40, "silent target: nothing passes, and the run ends soon")

b = Bench(wired=False)
rc, rows = b.run(tool, "can.json")
check(rc == 1 and rows and passed(rows) == 0 and all("no fault was injected (clean)" in r["observed"] for r in rows),
      "FPGA not on the bus: nothing passes, not even the tolerated scenarios")

with tempfile.TemporaryDirectory() as tmp:
    j, c = os.path.join(tmp, "r.json"), os.path.join(tmp, "r.csv")
    subprocess.run([tool, "run", os.path.join(CAMPAIGNS, "multi.json"), "--json", j, "--csv", c], capture_output=True)
    with open(j) as f:
        plan = json.load(f)
    with open(c) as f:
        rows = list(csv.DictReader(f))
check(all(r["fault_observed"] is None and r["verdict"] == "PLANNED" for r in plan["results"]) and
      all(r["fault_observed"] == "" for r in rows) and plan["coverage"] == [] and
      (plan["summary"]["passed"], plan["summary"]["failed"]) == (0, 0), "dry run: a plan, no verdicts and no coverage")

print(f"\n{errors} TEST(S) FAILED" if errors else "\nALL TESTS PASSED")
sys.exit(1 if errors else 0)
