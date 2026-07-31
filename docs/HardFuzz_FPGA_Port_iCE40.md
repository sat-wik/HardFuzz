# HardFuzz — FPGA re-scope: Artix-7 → iCE40 (hand-buildable)

Moving the fault-injection engine off the **Xilinx XC7A35T (BGA)** onto a **Lattice
iCE40HX4K-TQ144 (leaded QFP)** makes the board hand-solderable and hand-routable, and
replaces cloud Vivado with a **local open-source toolchain** — with **zero loss of product
capability** (the RTL uses ~5% of the Artix; the control buses are slow). See the analysis
in the chat/roadmap; this doc is the *how*.

## Why this part
- **TQFP-144, 0.5 mm leaded** — hand-solderable, hand-routable (likely 2-layer). No BGA fanout.
- **iCE40HX4K = HX8K die → ~7680 LUTs** via the open toolchain; the whole `multi_inject_top`
  is ~1–2k LUTs. Enormous headroom.
- **~105 I/O** (need ~30). **KiCad stock symbol + footprint** (regenerate the sheet directly).
- **Open toolchain** (yosys + nextpnr + icestorm) runs locally on macOS — **no more Vivado VM**.
- Sourceable from Digikey/Mouser (for JLCPCB turnkey, Gowin is better stocked but has no
  KiCad symbol/open toolchain — iCE40 wins for a DIY/open board).

## What ports unchanged
The RTL is **plain Verilog with no Xilinx IP** — the fault cores move as-is:
`spi_slave`, `i2c_slave`, `frame_corrupt`, `bitflip_inj`, `timing_distort`, `ctrl_regs`,
`uart_rx/tx`, `multi_inject_top`. Oversampling runs at the 12 MHz board clock, so no
clock-IP dependency. Open-drain I2C (`assign scl = scl_oe ? 1'bz : 1'b0`) synthesizes to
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
| Aux rails | 1.8 V (VCCAUX) | **none** — iCE40 needs only 1.2 V + 3.3 V (VPP tied to 3.3 V) |

## New build flow (all local, open-source)

```bash
brew install --cask oss-cad-suite   # or download from YosysHQ; gives yosys/nextpnr/icestorm
yosys -p 'synth_ice40 -json hf.json' rtl/*.v
nextpnr-ice40 --hx8k --package tq144 --pcf hardfuzz.pcf --json hf.json --asc hf.asc
icepack hf.asc hardfuzz.bin
iceprog hardfuzz.bin                 # program the config SPI flash
```

That's the whole toolchain — no accounts, no VM, runs on the Mac in seconds.

## Port checklist
- [ ] Write `hardfuzz.pcf` — map the top-level ports to TQ144 pins (from the regenerated
      schematic sheet's net→pin assignment).
- [ ] Confirm the design closes timing at 12 MHz on `--hx8k` (trivially — it's tiny/slow).
- [ ] Pin the **config SPI** signals to the iCE40's dedicated config pins (per the HX4K
      TQ144 datasheet) so power-up boot from the flash works.
- [ ] Rebuild each sim's expectations unchanged (RTL is identical); re-verify on hardware.
- [ ] Program the flash with `iceprog`; check the heartbeat LED.

## Effort
Small–moderate: the cores are untouched, the clock likely needs nothing, and the toolchain
is simpler than Vivado. Real work is the `.pcf` + config-pin mapping + one hardware
re-validation pass. Days, not weeks — and it removes the cloud-Vivado and BGA-routing pain
permanently.

## Power-tree impact (board)
The power sheet simplifies: **+1V0 buck → +1V2**, and the **+1V8 LDO is removed** (iCE40
needs no 1.8 V; `VPP_2V5` ties to 3.3 V). So the board loses a regulator. See
`gen/power_sheet.py` — this is the one other sheet to touch alongside the FPGA sheet.
