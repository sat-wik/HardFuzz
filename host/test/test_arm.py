#!/usr/bin/env python3
"""Self-check for arm.py against a fake serial port. Needs no board and no pyserial."""
import contextlib
import io
import os
import sys
import types

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


class FakeSerial:
    """Applies ctrl_regs writes to `regs` and keeps a copy after every write."""
    regs = [0] * 8
    steps = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def write(self, data):
        cmd, addr, value = data
        assert cmd == 0x57
        FakeSerial.regs[addr] = value
        FakeSerial.steps.append(list(FakeSerial.regs))

    def flush(self):
        pass


sys.modules["serial"] = types.SimpleNamespace(Serial=FakeSerial)
import arm  # noqa: E402  (needs the fake module above)

arm.time = types.SimpleNamespace(sleep=lambda s: None)
errors = 0


def check(cond, what):
    global errors
    print(f"{'PASS' if cond else 'FAIL'}: {what}")
    errors += not cond


def run(*argv):
    FakeSerial.steps = []
    sys.argv = ["arm.py", "--port", "fake", *argv]
    with contextlib.redirect_stdout(io.StringIO()):
        arm.main()
    return FakeSerial.steps


# command line -> registers 0..4 it must end with
CASES = {
    ("arm", "--frame", "261", "--bit", "3"):       [1, 5, 1, 3, 0],
    ("i2c", "--byte", "2", "--stretch", "60000"):  [1, 2, 0x60, 0xEA, 1],
    ("can", "--bit", "300", "--width", "6"):       [1, 44, 1, 6, 2],
}
ends = clean = True
for first in CASES:
    for second, want in CASES.items():
        run(*first)
        steps = run(*second)
        ends &= steps[-1][:5] == want
        clean &= all(s[0] == 0 for s in steps[:-1])
check(ends, "arm.py: every command ends armed with the right registers")
check(clean, "arm.py: stays disarmed until the last write, for all 9 switches")
run("disarm")
check(FakeSerial.regs[0] == 0, "arm.py: disarm clears reg0")

print(f"\n{errors} TEST(S) FAILED" if errors else "\nALL TESTS PASSED")
sys.exit(1 if errors else 0)
