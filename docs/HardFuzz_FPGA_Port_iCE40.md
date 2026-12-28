# HardFuzz — FPGA re-scope: Artix-7 → iCE40 (hand-buildable)

Moving the fault-injection engine off the **Xilinx XC7A35T (BGA)** onto a **Lattice
iCE40HX4K-TQ144 (leaded QFP)** makes the board hand-solderable and hand-routable, and
replaces cloud Vivado with a **local open-source toolchain** — with **zero loss of product
capability** (the RTL uses ~5% of the Artix; the control buses are slow). See the analysis
in the chat/roadmap; this doc is the *how*.

## Why this part
- **TQFP-144, 0.5 mm leaded** — hand-solderable, hand-routable (the board is 4-layer). No BGA fanout.
- **iCE40HX4K = HX8K die → ~7680 LUTs** via the open toolchain; the whole `multi_inject_top`
  is ~1–2k LUTs. Enormous headroom.
- **~105 I/O** (need ~30). **KiCad stock symbol + footprint** (regenerate the sheet directly).
- **Open toolchain** (yosys + nextpnr + icestorm) runs locally on macOS — **no more Vivado VM**.
- Sourceable from Digikey/Mouser (for JLCPCB turnkey, Gowin is better stocked but has no
  KiCad symbol/open toolchain — iCE40 wins for a DIY/open board).

## What ports unchanged
The RTL is **plain Verilog with no Xilinx IP** — the fault cores move as-is:
`spi_slave`, `i2c_slave`, `frame_corrupt`, `bitflip_inj`, `timing_distort`, `ctrl_regs`,
`uart_rx/tx`. The combined SPI + I2C logic moved from `multi_inject_top` into
`multi_inject_core`, which the Cmod top and the board top now share. Oversampling runs at the 12 MHz board clock, so no
clock-IP dependency. Open-drain I2C (`assign scl = scl_oe ? 1'b0 : 1'bz`) synthesizes to
iCE40 tri-state I/O directly.

## What changes

| Area | Artix-7 (was) | iCE40 (now) |
|---|---|---|
| Toolchain | Vivado (cloud VM) | **yosys + nextpnr-ice40 + icestorm**, local (`oss-cad-suite`) |
| Constraints | `.xdc` | **`.pcf`** (`set_io <name> <pin>`) |
| Clock | 12 MHz direct (no MMCM) | 12 MHz direct on a **GBIN** pin; add `SB_PLL40_CORE` only if a faster oversample clock is wanted |
| Config | QSPI (x4) master | **SPI (x1) flash** on the iCE40 config pins (`SPI_SS_B/SCK/SO/SI`) + `CRESET`/`CDONE` |
| Bitstream | `.bit` | `yosys → nextpnr → icepack → .bin`, program with `iceprog` |
| Core voltage | 1.0 V (VCCINT) | **1.2 V (VCC)** |
| Aux rails | 1.8 V (VCCAUX) | **none** — iCE40 needs only 1.2 V + 3.3 V (`VPP_2V5` tied to 3.3 V, `VPP_FAST` left open) |

## New build flow (all local, open-source)

```bash
# yosys, nextpnr-ice40 and icestorm: download the OSS CAD Suite
# from github.com/YosysHQ/oss-cad-suite-build
make sim-board       # simulate the board top level (Icarus only)
make bit-ice40       # yosys -> nextpnr-ice40 -> icepack: build/ice40/hardfuzz_v1.bin
make sim-ice40       # the same simulation on the yosys netlist
make prog-ice40      # iceprog: write the config SPI flash through J1 "FPGA USB"
```

The board top level is `rtl/hardfuzz_v1_top.v`. `nextpnr-ice40` runs with `--freq 12`, so the build
stops if the design misses 12 MHz. Leave the bitstream configuration clock at its default.
The four tools must be on the `PATH` (in the OSS CAD Suite: its `bin` folder).

Result with OSS CAD Suite 2026-12-27 (not run on a board yet):

| | Used | Available |
|---|---|---|
| Logic cells | 880 | 7680 with these tools, 3520 in Lattice's HX4K specification |
| Flip-flops | 390 | one per logic cell |
| Block RAM | 0 | 32 with these tools, 20 in the specification |
| I/O | 26 | 107 |
| Global buffers | 3 | 8 |

The only clock, `clk12`, reaches at least 95 MHz over 20 placement seeds (nextpnr and icetime), and
12 MHz is needed. nextpnr accepts every pin in the `.pcf` without a warning.

That's the whole toolchain — no accounts, no VM, runs on the Mac in seconds.

## Port checklist
- [x] Pin file: `constraints/hardfuzz_v1.pcf`, generated from the schematic by
      `gen/build_board.py`. Do not edit it by hand.
- [x] Board top-level RTL: `rtl/hardfuzz_v1_top.v`, simulated by `sim/tb_hardfuzz_v1.v`. Its ports
      are named as in the `.pcf`. It:
  - sets `spi_miso_oe = sel_spi & ~spi_cs`, low during reset, and keeps `spi_miso` hi-Z otherwise
    (U16 drives that pin when the enable is low);
  - ANDs the two host UART receive lines (`host_txd`, `ft_uart_tx`) and drives both transmit
    lines (`host_rxd`, `ft_uart_rx`). Only one host may send at a time;
  - makes its own power-on reset (1024 clocks, 85 us), because no button reaches an FPGA I/O pin;
  - holds unused outputs at idle: `spio_cs`, `uart_ttx`, `uart2_tx` high; `spio_sclk`,
    `spio_mosi` low;
  - drives the heartbeat (`led_hb`) and armed (`led_arm`) LEDs;
  - adds CAN as protocol 2 (`reg4 = 2`), with the registers and status bytes of
    `can_inject_top`. `can_txd` stays high unless CAN is selected and armed.
- [x] The design fits and closes timing at 12 MHz: `make bit-ice40`.
- [x] The **config SPI** signals are on the iCE40's dedicated config pins (67, 68, 70, 71), so
      it boots from the flash at power-up.
- [x] The existing testbenches pass unchanged (`make sim`).
- [ ] Re-verify the injectors on hardware.
- [ ] Program the flash with `make prog-ice40`; check the heartbeat LED.

## Effort
Small–moderate: the cores are untouched, the clock likely needs nothing, and the toolchain
is simpler than Vivado. The work left is one hardware
re-validation pass. Days, not weeks — and it removes the cloud-Vivado and BGA-routing pain
permanently.

## Power-tree impact (board)
The power sheet simplifies: **+1V0 buck → +1V2**, and the **+1V8 LDO is removed** (iCE40
needs no 1.8 V; `VPP_2V5` ties to 3.3 V). So the board loses a regulator. +1V2 starts first and
its power-good enables +3V3. This is done, see `gen/power_sheet.py`.
