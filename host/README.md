# host/

Host-side tooling. Talks to the FPGA over the Cmod's USB-UART bridge (115200 8N1) —
the "C layer" from the product plan lives here on the host, not on the FPGA (no FTDI
FT232H or on-FPGA soft CPU needed).

## Now

- **`arm.py`** — arm / disarm / inspect the injectors over the Cmod USB port.
  ```
  pip install pyserial
  # SPI bit-flip (spi_inject_top):
  python3 arm.py --port /dev/tty.usbserial-XXXX arm --frame 5 --bit 3
  # I2C clock stretch (i2c_inject_top):  byte to target, hold in 12 MHz cycles
  python3 arm.py --port /dev/tty.usbserial-XXXX i2c --byte 2 --stretch 2400
  python3 arm.py --port /dev/tty.usbserial-XXXX status     # frame_idx, inj/stretch count
  python3 arm.py --port /dev/tty.usbserial-XXXX disarm
  ```
  Add `can --bit 40 --width 1` for the CAN corruptor. Every arm command disarms first, so a
  switch from one fault to another never runs with mixed settings. Find the port with
  `ls /dev/tty.usbserial-*` (macOS). All three injectors share `ctrl_regs`, so the
  subcommands just write the same registers with the right meaning per top.

## C++ campaign layer (Month 3)

Header-only C++17 library (`include/hardfuzz/`) + the `hardfuzz` CLI — the
`FaultCampaign` / coverage / scheduling / reporting layer from the product plan.
`arm.py` is the throwaway ancestor of `RegClient`.

```
make            # build the CLI + run the self-test (no board needed)
make run        # dry-run the example campaign through the CLI
```

Pieces:
- **`RegClient`** (`reg_client.hpp`) — arms each injector over a `Transport`
  (`SerialTransport` for the Cmod, `MockTransport` emulates `ctrl_regs` for offline tests).
- **`CoverageTracker` + `Scheduler`** (`coverage.hpp`) — bitmap of faulted
  `(protocol, a, b)` tuples; the scheduler runs the least-covered fault first, so
  duplicate tuples deprioritize automatically.
- **`CampaignRunner`** (`campaign.hpp`) — arm → run DUT → record verdict → update coverage. In live
  mode, and on the ESP32, it also reads the fault back from the FPGA after arming, and after the
  target's answer it checks that the injection counter has moved.
- **`report.hpp`** — JSON/CSV export with IEC 61508 traceability fields.

CLI:
```
# dry run: coverage-guided schedule + exact arm bytes, no board
hardfuzz run campaigns/example.json --json report.json --csv report.csv --html report.html

# live: arm the FPGA (Cmod UART) + drive the STM32 for real pass/fail verdicts
hardfuzz run campaigns/i2c.json \
    --arm-port /dev/cu.usbserial-XXXX \       # Cmod (ctrl_regs)
    --dut-port /dev/cu.usbmodemXXXX  \        # STM32 (run-command firmware)
    --html report.html
```
`--json` / `--csv` / `--html` all optional. HTML is a self-contained, light/dark-aware
evidence page (summary, color-coded verdicts, coverage bars) — `open report.html`.
Live mode exits nonzero if any scenario fails (CI-friendly).

Campaign JSON (`campaigns/example.json`): each fault takes role-named params —
SPI `frame`/`bit`, I2C `byte`/`stretch_cycles`, CAN `bit`/`width` — plus `expect`
(`detected`|`tolerated`) and a `requirement` tag for traceability.

The test itself did not work if the DUT answers `RESULT E` or not at all, if the FPGA does not
answer, or if it injected nothing (dead bus, loose wire, missing transceiver). The scenario then
fails whatever it expected, and the report says "test did not run" with the reason. It counts
neither as "detected" nor as "tolerated": `fault_observed` is `null` in JSON and empty in CSV, and
the fault does not count as covered.

Two things this check cannot see:
- **A clock stretch shorter than the target's own SCL low time** changes nothing on the bus, but
  the FPGA counts it. At 100 kHz that is anything below 60 cycles; the campaigns here use 100 or more.
- **The wrong Cmod bitstream.** A CAN fault on a bitstream without CAN can pass once, because
  another counter sits at the address of `corrupt_count`. Load the top that has the campaign's
  protocol.

CAN campaigns aim at single bits of the frame that `main_multi.c` sends:
`campaigns/can.json` has 12 scenarios, one or two per part of the frame, and `can_sweep.json`
covers every start bit with widths 1 and 6, except the last end-of-frame bit, where the receiver
has already accepted the frame. `python3 campaigns/gen_can_sweep.py --bits` lists the
bits. After a change to the frame in `firmware/src/can.h`, change the generator too and write
`can_sweep.json` again; `make` checks that they agree.

**Status:** library + CLI built and self-tested against mocks (`make`). Live mode is
implemented end to end — it needs the STM32 **run-command firmware** (send `'R'` → the
STM32 runs one transaction and prints a `RESULT` line), which `firmware/main.c` and
`main_i2c.c` now include. The self-test covers both dry-run and the serial `RESULT` parsing, and
`test/test_live.py` runs the real CLI in live mode against a simulated FPGA and target. The check
that the FPGA injected is newer than the last run on hardware.
