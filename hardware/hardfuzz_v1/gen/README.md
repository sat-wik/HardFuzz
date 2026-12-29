# kigen — HardFuzz v1 board generator

The v1 board is captured **as code**: [`kigen.py`](kigen.py) emits KiCad 10 `.kicad_sch`
files, each `*_sheet.py` defines one sheet's parts and nets, and two more scripts lay out and
route the board. Tools used: KiCad 10.0.9, Freerouting 1.9.0 (needs Java).

Run from `hardware/hardfuzz_v1/`:

```bash
KCLI=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
KPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3

python3 gen/build_board.py                     # schematics, constraints/hardfuzz_v1.pcf, hardware/bom.csv
$KCLI sch erc -o /tmp/erc.rpt hardfuzz_v1.kicad_sch                                 # rules
$KCLI sch export netlist --format kicadxml -o /tmp/n.xml hardfuzz_v1.kicad_sch     # connectivity

$KPY gen/board_layout.py                       # writes hardfuzz_v1.kicad_pcb from scratch
$KPY gen/route_board.py /path/to/freerouting-1.9.0.jar        # autoroute and finish
$KCLI pcb drc --refill-zones --schematic-parity -o /tmp/drc.rpt hardfuzz_v1.kicad_pcb
python3 gen/export_fab.py                      # fabrication files -> build/fab/ (not in git)
```

Always build all sheets together with `build_board.py`. Which nets cross sheets is only known
with all of them loaded, so a sheet written alone would not connect to the others.

## How it works

- **Authoritative symbols.** Each component's library symbol is pulled *verbatim* from
  KiCad's stock `.kicad_sym` files (`/Applications/KiCad/.../symbols`) — no re-serialized
  guesswork. Pin coordinates come from the same source, so labels land exactly on pins.
- **`extends` / derived symbols are flattened.** KiCad embeds derived symbols (e.g.
  `AP2112K-1.8` → `AP2204K-1.5`) with the parent's drawing copied in and child units
  renamed to the derived base; `kigen` does this so derived parts net correctly.
- **Connectivity via net labels.** Every component is placed at rotation 0 (transform is
  just a Y-flip) and each pin gets a local net-label at its endpoint. Same label name =
  same net — no fragile wire routing. Two pins with the same net join (verified in the
  netlist). Power symbols (`power:+3V3`, `GND`, …) merge into global rails.

The output is an **electrically-correct, ERC-checkable "netlist as schematic."** Aesthetic
placement/routing is left to eeschema; `kigen` guarantees the connections.

## Format notes (hard-won)

- KiCad 10.0.4 writes schematic format **`20260306`** — declare exactly this.
- The root needs `(embedded_fonts no)`; a `(title_block ...)` is expected.
- In `lib_symbols`, only the **top-level** symbol takes the `lib:name` id; child units keep
  a bare `<base>_<unit>_<style>` name whose base matches the top's un-prefixed name.
- Stock `.kicad_sym` libs are a newer format (`20251024`) than old bundled templates
  (`20250114`); mixing the version token with newer tokens is what made early files fail
  to load.

## Sheets

Each `*_sheet.py` has `populate(s)`, which adds its parts and nets to a schematic.
`build_board.py` assembles them into a **hierarchical project**: one readable sub-sheet per
subsystem (`fpga/power/can/levelshift/usb/esp32.kicad_sch`) plus a root `hardfuzz_v1.kicad_sch`
that instantiates all six. Cross-sheet signals are emitted as **global labels** (connect by name
across the hierarchy); block-internal nets stay local; rails are global via power symbols.

| Script | Contents |
|---|---|
| `fpga_sheet.py` | iCE40HX4K-TQ144, 12 MHz oscillator, reset button, DONE / heartbeat / armed LEDs, PLL filters. Its `SIG` table is the single source for the FPGA pins |
| `power_sheet.py` | two bucks from +5V: +1V2 (TLV62566) first, then +3V3 (TLV62569) enabled by its power-good; test points |
| `can_sheet.py` | SN65HVD230, split 120R termination behind JP1, screw terminal |
| `levelshift_sheet.py` | 2x SN74LVC8T245, SN74LVC1T45 (SPI MISO), BSS138 I2C shifters, VREF fuse / clamp / sense, Qwiic and the two 2x10 headers |
| `usb_sheet.py` | FT2232HQ, 93LC56B descriptor EEPROM, USB-C, config flash, SN74CBTLV3125 switch between the two (drawn with the 74LVC125 symbol, same pinout) |
| `esp32_sheet.py` | ESP32-S3-WROOM-1, its USB-C, reset and boot buttons, DUT UART header |
| `build_board.py` | root + six sub-sheets: 182 parts, 270 nets. Also writes `constraints/hardfuzz_v1.pcf` and `hardware/bom.csv` |
| `parts.py` | part numbers and makers for every part that is bought; the build stops if one is missing |
| `sexp_parser.py` | KiCad file parser, copied from the kicad-happy project (MIT licence, notice in the file) |

`check()` in `kigen.py` reports accidental net shorts at build time ("collisions", must be 0).
ERC gives warnings but must give no errors.

## PCB: `board_layout.py` and `route_board.py`

Both need KiCad's own Python, for `pcbnew`.

1. **`board_layout.py`** exports the netlist from the schematic and writes
   `../hardfuzz_v1.kicad_pcb` **from scratch, so hand edits to that file are lost**. It draws the
   100 x 80 mm outline with five M3 holes, places every part from its `PLACE` table, adds the GND
   (In1) and +3V3 (In2) planes, and lays the critical copper: USB pairs, bucks, core supply, PLL
   filters, clock and plane vias.
2. **`route_board.py`** marks In1/In2 as planes, runs Freerouting on the rest and imports the
   result. If a net is still open it runs Freerouting again from that result, up to six times. Then
   `finish_board.py` adds the ground pours, stitching vias, silkscreen, title block and stackup.
   It refuses a board that is already finished; run `board_layout.py` first.

If `route_board.py` is interrupted, or stops because a net is still open, the board file is left routed but
without pours and silkscreen. A finished board reads "HardFuzz v1 rev B" on the top silkscreen. If
yours does not, fix the reported error and run both steps again. DRC must then give 0 errors and 0
unconnected items. Warnings about silkscreen over the board edge are expected, and one that U12's
footprint differs from the library: `board_layout.py` widens any hole under 0.3 mm to 0.3 mm, the size
of our vias. Some board houses charge extra below that.

No label is under 1.0 mm high, because JLCPCB says smaller text may not be readable. The fixed labels
are in the `LABELS` table in `finish_board.py`, the pin tables on the back in `pin_tables()`, and the
part numbers find their own places. `NO_ROOM` lists ten parts that have no label. If the script
reports `NO PLACE FOUND`, another part has lost its number: move something, or add it to `NO_ROOM`
and to the bring-up checklist.

To redo only the labels on a finished board (text edited by hand is replaced), then the factory files:

```bash
(cd gen && $KPY -c "import finish_board; finish_board.relabel()")
python3 gen/export_fab.py
```

`kigen_pcb.py`, `pcb_layout.py` and `place_board.py` are superseded and refuse to run, because
they would overwrite the routed board.
