# HardFuzz v2 — Build & Bring-Up Checklist

The ordered path from the repos to a working **standalone** unit (board runs campaigns, phone
app shows results, no PC). Each phase has commands, the files involved, and a "done when"
signal. The genuinely hard steps are flagged **⚠️**.

Dependency graph: **PCB → assembly → power → FPGA** and **ESP32 firmware** and **app** can
proceed in parallel once you have a board; **integration** needs all three.

---

## Phase 0 — Tools & decisions

- [ ] Install: **KiCad 10**, **ESP-IDF v5.5.7**, **Flutter SDK**, and the iCE40 tools **yosys**,
      **nextpnr-ice40** and **icestorm** (the OSS CAD Suite has all three, see
      [HardFuzz_FPGA_Port_iCE40.md](HardFuzz_FPGA_Port_iCE40.md)). Vivado is not needed.
- [ ] Decide fab/assembly: JLCPCB or PCBWay (they can also place the QFP/QFN parts for you).
- [ ] Skim [HardFuzz_v2_Standalone.md](HardFuzz_v2_Standalone.md) for the architecture.

---

## Phase 1: Check the PCB and export fab files

The layout is generated: 4 layers (signal / GND / +3V3 / signal), 100 x 80 mm, five M3 holes,
all parts on top. Do not re-arrange or re-route it by hand. To change it, edit the generators
([gen/README.md](../hardware/hardfuzz_v1/gen/README.md)); they overwrite the `.kicad_pcb`.

Run these in `hardware/hardfuzz_v1/`:

```bash
KCLI=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
$KCLI pcb drc --refill-zones --schematic-parity -o /tmp/drc.rpt hardfuzz_v1.kicad_pcb
python3 gen/export_fab.py        # gerbers, drill, positions, BOM, assembly drawing -> build/fab/
```

- [ ] **DRC:** 0 errors, 0 unconnected items, 0 schematic parity issues. Warnings about
      silkscreen over the board edge are expected (USB connectors, CAN terminal, ESP32 antenna).
      So is one warning that U12 does not match its library footprint: its 12 ground holes are
      0.3 mm here, not KiCad's 0.2 mm.
      The command prints one count for errors and warnings together. The report marks each item
      as `error` or `warning`.
- [ ] The top silkscreen reads "HardFuzz v1 rev B" and both outer layers have ground pours. If
      not, `route_board.py` did not finish: run `board_layout.py` and `route_board.py` again.
- [ ] Send the board house `build/fab/hardfuzz_v1_gerbers.zip`. `export_fab.py` runs DRC itself and
      refuses a board with errors, open nets or schematic differences. `build/` is not in git.
- [ ] Look at the gerbers in a viewer. The inner layers are named `GND` and `PWR_3V3`.
- **Done when:** DRC passes and the fab accepts the files.

---

## Phase 2 — Order & assemble

- [ ] **BOM:** [hardware/bom.csv](../hardware/bom.csv) has a part number for every line and
      notes on the ones that are easy to get wrong. `gen/build_board.py` rewrites it.
- [ ] **Buy U1 (ICE40HX4K-TQ144) and U2 (FT2232HQ) before ordering boards.** In December 2026
      stock was thin and lead times were long. Stock figures age, so check again.
- [ ] F1 must be reflowed or fitted with hot air, not an iron.
- [ ] Order boards (4 layers, 1.6 mm, 7628 prepreg, ENIG) and parts, or fab assembly with the
      position file. The smallest plated hole is 0.3 mm. The fab must accept a 0.15 mm
      annular ring (USB-C pins, the 12 holes under the ESP32, and vias). For assembly, check part
      rotations in the fab's preview.
- [ ] Populate: U1 is a TQFP-144 with 0.5 mm leads. U2 is a QFN-64 with a ground pad underneath,
      so it needs a stencil and hot air or reflow. Leave **J8** unfitted (fallback programming
      header). U14 must be the SN74CBTLV3125 bus switch, not a 74LVC125 buffer. Do not swap U6
      (TLV62569) and U7 (TLV62566): the package is the same, but pin 1 is not.
- [ ] Ten parts have no printed number: C33, C43, C60, C73, C96, C97, R22, R34, R45 and R46. Find
      them on `build/fab/hardfuzz_v1_assembly.pdf`, zoomed in on a screen: the numbers are too small
      on an A4 print. Do not swap R45 (7.5k, directly above R40) and R40 (4.7k): they set the reset
      voltage of U2. The LEDs are printed by function: D1 `PWR`, D42 `BEAT`, D43 `ARM`, D40 `DONE`,
      D50 `BLE`.
- [ ] Fit no shunts on **JP1** yet.
- **Done when:** a populated board with no visible shorts.

---

## Phase 3 — Power bring-up

Either USB-C port powers the board. The ports are joined through diodes, so both can be plugged
in at once.

- [ ] Before applying power, check with a meter that +5V, +3V3 and +1V2 are not shorted to GND
      (TP5, TP6).
- [ ] **At the first plug-in, watch +5V (TP1) with a scope**, single shot, trigger on the rising
      edge. The peak must stay below 6 V, the absolute maximum of U6. R7 is there to damp the
      ringing of the cable.
- [ ] Check the rails in the order they start:

| Order | Test point | Net | Expect |
|---|---|---|---|
| 1 | TP1 "5V" | `+5V` | USB voltage less a diode drop, roughly 4.5 to 5 V |
| 2 | TP3 "1V2" | `+1V2` (U7) | 1.2 V |
| 3 | TP4 "PG" | `PG_1V2` | high, at the +5V level, once +1V2 is good |
| 4 | TP2 "3V3" | `+3V3` (U6) | about 3.25 V; it starts only after PG goes high |

- [ ] The PWR LED (D1) is on. It hangs on +3V3.
- [ ] `VREF` is **not** a board rail. It reads 0 V until a target supplies it (see Phase 7).
- **Done when:** all rails are correct and nothing gets hot.

---

## Phase 4: FPGA bitstream

The pin file exists: [constraints/hardfuzz_v1.pcf](../constraints/hardfuzz_v1.pcf), generated
from the schematic. The top level is [rtl/hardfuzz_v1_top.v](../rtl/hardfuzz_v1_top.v). It passes
simulation, fits the FPGA and meets 12 MHz; it has not run on a board yet.

What it does on this board:

- SPI, I2C and CAN injection in one bitstream. `reg4` selects the protocol: 0 = SPI, 1 = I2C,
  2 = CAN. SPI is the default after power-up, so the FPGA drives the target's MISO as soon as CS
  goes low, armed or not. Do not leave another SPI slave on the same CS.
- The ESP32 and the FT2232 share the control UART, and both receive every reply. Let only one of
  them send at a time.
- It resets itself for 85 us after the bitstream loads. SW1 ("FPGA RESET") pulls CRESET low,
  which reloads the bitstream.
- The peripheral side of J4 (`SPIO_*`, `UART_TTX`) and `UART2_TX` stay at their idle levels.
  `TRIG_IN` is ignored. Inline mode is not implemented.

Steps:

- [ ] **Simulate:** `make sim`, and `make sim-ice40` for the synthesized netlist. All testbenches
      print "ALL TESTS PASSED".
- [ ] **Build:** `make bit-ice40`. It writes `build/ice40/hardfuzz_v1.bin` and stops if the design
      misses 12 MHz. Leave the bitstream configuration clock at its default. Do not select a
      faster one. The Makefile targets `bit`, `prog` and `prog-flash` are for the Cmod A7 only.
- [ ] **Program the flash** through J1, the port marked **"FPGA USB"**: `make prog-ice40`,
      or `openFPGALoader -b ice40_generic -f build/ice40/hardfuzz_v1.bin`. The iCE40 has no JTAG. Loading to
      SRAM (`iceprog -S` or `openFPGALoader -m`) does not work here, because U14 connects the
      FT2232 to the SPI pins only while CRESET is low.
- [ ] Leave the FT2232 USB ID at 0403:6010. With another ID `iceprog` does not find the board.
- **Done when:** D40 ("DONE") is lit, D42 ("BEAT") blinks at about 1 Hz, and the FPGA answers a
  register read on the second serial port of J1 (115200 baud).

---

## Phase 5 — ESP32 firmware  ⚠️ (first run on hardware)

It builds, and its campaign logic is tested on a PC (`make -C firmware test-esp32`). Bluetooth and
the UARTs have never run.

- [ ] `cd firmware/esp32 && idf.py set-target esp32s3 && idf.py build`.
- [ ] Flash over J6, the port marked **"ESP32 USB"**: `idf.py -p <port> flash monitor`.
- [ ] ⚠️ **Bluetooth:** the console says `advertising as "HardFuzz"`. Scan with **nRF Connect** on a
      phone: "HardFuzz" shows up with its service UUID, and after connecting there are 5
      characteristics and D50 ("BLE") lights. If not, compare
      [ble_service.cpp](../firmware/esp32/main/ble_service.cpp) with the ESP-IDF `bleprph` example.
- [ ] **Memory:** push the longest campaign you want to use. The console then prints the lowest
      free stack and heap so far. Neither was measured on a chip yet.
- [ ] **UART sanity:** confirm the ESP↔FPGA UART (IO17/18) with a logic analyzer; send a
      **manual arm** (write `10 00 05 00 03 00` to Control: SPI, frame 5, bit 3) and confirm D43
      ("ARM") lights and Status says "armed". "FPGA does not answer" means that this UART or the
      FPGA is not working. STOP (write `02`) turns D43 off. The injection itself needs a target on the bus (Phase 7).
- [ ] Confirm the ESP↔DUT UART (IO4/5) at J7. It passes through U13 and U10, so it works only
      when the FPGA is configured (CDONE enables both buffers) **and** a target supplies `VREF`.
- **Done when:** the board advertises over BLE and can arm the FPGA.

---

## Phase 6 — Phone app

- [ ] `cd app && flutter create --empty --platforms=android,ios . && flutter pub get` (generates `android/`
      + `ios/`), then `flutter analyze && flutter test`.
- [ ] **BLE permissions:** iOS `Info.plist` → `NSBluetoothAlwaysUsageDescription`; Android
      `AndroidManifest.xml` → `BLUETOOTH_SCAN`, `BLUETOOTH_CONNECT` (+ location on older API). The
      exact lines are in [app/README.md](../app/README.md).
- [ ] `flutter run` on a **physical phone** (BLE needs real hardware).
- **Done when:** the app scans, connects, and shows Device Info with "FPGA ready" and, once a
  target is connected, its `VREF`.

---

## Phase 7 — System integration

Target connectors:

| Connector | Pins |
|---|---|
| **J7** "DUT UART" | 1 TX (board to DUT), 2 RX (DUT to board), 3 GND, 4 VREF |
| **J2** Qwiic (I2C) | 1 GND, 2 VREF, 3 SDA, 4 SCL |
| **J5** CAN | 1 CANH, 2 CANL, 3 GND |
| **J3** "BUS TAP" | 1 SPI SCLK, 3 MOSI, 5 MISO, 7 CS, 9 VREF, 11 SDA, 12 TRIG_IN, 13 UART_TTX, 15 UART_TRX, 17 TRIG_OUT, 19 SCL; all other pins GND |
| **J4** "TARGET", MCU side | 1 SPI SCLK, 3 MOSI, 4 MISO, 5 CS, 7 UART_TRX, 8 UART2_TX, 9 VREF; 2, 6, 10 GND |
| **J4** "TARGET", peripheral side | 12 SPIO_SCLK, 13 SPIO_MOSI, 14 SPIO_MISO, 15 SPIO_CS, 16 TRIG_OUT, 17 UART_TTX, 18 UART2_RX, 20 TRIG_IN; 11, 19 GND |

Lines into HardFuzz: SPI SCLK, MOSI and CS, UART_TRX, UART2_RX, SPIO_MISO, TRIG_IN. Lines out of
HardFuzz: SPI MISO, UART_TTX, UART2_TX, SPIO_SCLK, SPIO_MOSI, SPIO_CS, TRIG_OUT.

- [ ] **VREF comes from the target.** Connect the target's logic supply to one VREF pin (J7.4,
      J2.2, J3.9 or J4.9; they are the same net). It must stay **within 3.3 to 5 V**. Measure it
      before you connect it: 12 V by mistake can damage the buffers.
- [ ] **Qwiic:** the supply pin of J2 is VREF. With a 5 V target, do not plug in boards that
      accept only 3.3 V.
- [ ] **I2C pull-ups:** 4.7k to VREF are on the board. Cut JP2 and JP3 if the bus has its own.
- [ ] **CAN termination (JP1):** fit shunts only when HardFuzz is at the end of the CAN bus.
      Place them horizontally, one on pins 1-2 and one on pins 3-4. A vertical shunt on 1-3 would
      short CANH to CANL.
- [ ] Flash the DUT (STM32) with the run-command firmware
      ([firmware/src/main_multi.c](../firmware/src/main_multi.c)).
- [ ] **CAN, from a PC.** Do this before you move the UART in the next step: it uses the NUCLEO's
      ST-LINK port. Wire two SN65HVD230 modules and run
      `host/campaigns/can.json` (12 scenarios) as described under "CAN" in
      [firmware/README.md](../firmware/README.md). It has only run in simulation so far. With the
      injector off the NUCLEO must report "CAN clean"; if not, fix the wiring first. Do not run a
      campaign from the phone at the same time.
- [ ] Wire the DUT's UART to J7: J7.1 to
      the DUT's RX, J7.2 to the DUT's TX, plus GND and VREF. On a NUCLEO-F446RE that UART
      (PA2/PA3) goes to the ST-LINK by default: open SB13 and SB14 and close SB62 and SB63 first
      (ST manual UM1724, "USART communication"). Then D1 is TX and D0 is RX.
- [ ] Wire the target bus: SPI to J3 or the MCU side of J4, I2C to J2 or J3.
- [ ] In the app: pick **"Mixed SPI + I2C"**, **Push & Run**, watch results stream, tap
      **Export PDF**.
- [ ] Cross-check against the known-good host result: `host/campaigns/multi.json` was **7/7**
      on the v1 bench flow. The app's preset has the same 7 faults, so expect 7/7.
- **Done when:** a full campaign runs from the phone with no PC, results stream live, and the
      evidence PDF exports.

---

## Phase 8 — Validation

- [ ] Full campaign, verdicts match the bench baseline.
- [ ] **Power-cycle test:** unplug/replug, run again from the phone only — proves standalone.
- [ ] (Optional) BLE range + a longer coverage-guided sweep.

---

## Risk map (where time actually goes)

| Step | Risk | Mitigation |
|---|---|---|
| Board top-level RTL (Ph.4) | Medium: builds and simulates, never run on a board | `make sim`, `make sim-ice40` and `make bit-ice40` after every RTL change |
| Power at first plug-in (Ph.3) | Medium: +5V overshoot | Scope on TP1, peak below 6 V |
| Bluetooth and UARTs (Ph.5) | Medium: builds, never run on a board | Follow ESP-IDF `bleprph`; verify with nRF Connect |
| Antenna (Ph.2) | Medium: silent BLE range loss | The ESP32 antenna hangs over the top edge; keep metal and the enclosure away from it |
| Generic parts (Ph.2) | Low: procurement | Part numbers are in `bom.csv` |

The fault cores, the campaign engine, the schematic and layout, the wire contracts and the app
logic are in the repo, and so is the board top-level RTL (built and
simulated). Still open: the first run on a board, for the FPGA and for the ESP32.
