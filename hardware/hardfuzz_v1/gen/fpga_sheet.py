#!/usr/bin/env python3
"""HardFuzz — FPGA sheet, iCE40HX4K-TQ144 (see ../../docs/HardFuzz_FPGA_Port_iCE40.md).

Re-scoped off the Artix-7 BGA onto a hand-solderable leaded QFP (TQFP-144). The
fault-injection RTL uses ~5% of the part, so nothing is lost; the board becomes
hand-routable and the toolchain becomes local/open (yosys/nextpnr/icestorm).

Net assignment by pin name: VCC/VCCPLL -> +1V2 (core), VCCIO/VCC_SPI/VPP -> +3V3,
GND -> GND, CDONE/CRESET -> config housekeeping, a GBIN pin -> CLK12, and the bus +
config-SPI-flash signals onto plain I/O. Spare I/O -> NC.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from kigen import Schematic
import sexp_parser as S

SYMDIR = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols"
FPGA = "FPGA_Lattice:ICE40HX4K-TQ144"
FP_FPGA = "Package_QFP:TQFP-144_20x20mm_P0.5mm"
OSC = "Oscillator:ASE-xxxMHz"
C, R, LED, SW = "Device:C", "Device:R", "Device:LED", "Switch:SW_Push"
FP_C = "Capacitor_SMD:C_0402_1005Metric"
FP_R = "Resistor_SMD:R_0402_1005Metric"

# bus signals -> plain I/O (order fixed; the .pcf maps these names to the pins below).
# config-SPI flash (SCK/SI/SO/SS) must land on the iCE40's dedicated config pins — verify
# against the HX4K TQ144 datasheet when writing the .pcf.
BUS = ["SPI_SCLK", "SPI_MOSI", "SPI_MISO", "SPI_CS", "I2C_SCL", "I2C_SDA",
       "UART_TTX", "UART_TRX", "CAN_TXD", "CAN_RXD", "TRIG", "HOST_TXD", "HOST_RXD",
       "FLASH_SCK", "FLASH_MOSI", "FLASH_MISO", "FLASH_CS"]


def _pins_named():
    doc = S.parse_file(os.path.join(SYMDIR, "FPGA_Lattice.kicad_sym"))
    def find(n, nm):
        for x in n:
            if isinstance(x, list) and x and x[0] == "symbol" and len(x) > 1 and x[1] == nm:
                return x
    sym = find(doc, "ICE40HX4K-TQ144")
    out = []
    for u in sym:
        if isinstance(u, list) and u and u[0] == "symbol":
            for k in u:
                if isinstance(k, list) and k and k[0] == "pin":
                    a = S.find_first(k, "name"); b = S.find_first(k, "number")
                    if a and b:
                        out.append((b[1], a[1]))
    return out


def _netmap():
    net, io_pins, clk_set = {}, [], False
    for num, name in _pins_named():
        if name.startswith("VCCIO") or name == "VCC_SPI" or "VPP" in name:
            net[num] = "+3V3"
        elif name == "VCC" or name.startswith("VCCPLL"):
            net[num] = "+1V2"
        elif name.startswith("GND"):
            net[num] = "GND"
        elif name == "CDONE":
            net[num] = "FPGA_DONE"
        elif "CRESET" in name:
            net[num] = "FPGA_CRESET"
        elif "CBSEL" in name:
            net[num] = "GND"                     # SPI-master config select
        elif name == "NC":
            continue
        elif "GBIN0" in name and not clk_set:
            net[num] = "CLK12"; clk_set = True   # clock on a global-buffer pin
        elif name.startswith("IO"):
            io_pins.append(num)
    for sig, num in zip(BUS, io_pins):
        net[num] = sig
    return net


def populate(s):
    def gnd(x, y, ref): s.add("power:GND", ref, "GND", x, y, {"1": "GND"})
    def rail(net, x, y, ref): s.add(f"power:{net}", ref, net, x, y, {"1": net})
    def cap(ref, val, net, x, y): s.add(C, ref, val, x, y, {"1": net, "2": "GND"}, FP_C)

    nets = _netmap()
    nunits = s.lib.unit_count(FPGA)
    locs = [(160, 150), (430, 150), (160, 470), (430, 470), (700, 150)]
    for u in range(1, nunits + 1):
        x, y = locs[(u - 1) % len(locs)]
        s.add(FPGA, "U1", "ICE40HX4K-TQ144", x, y, nets, FP_FPGA,
              unit=u, stub=False, nc_unused=True, mpn="ICE40HX4K-TQ144")

    rail("+3V3", 690, 470, "#PWR40"); rail("+1V2", 720, 470, "#PWR41")
    gnd(760, 470, "#PWR43")

    # 12 MHz oscillator
    s.add(OSC, "Y1", "12MHz", 690, 540, {"1": "+3V3", "2": "GND", "3": "CLK12", "4": "+3V3"},
          "Oscillator:Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm", mpn="ASE-12.000MHZ-LC-T")
    cap("C50", "100nF", "+3V3", 720, 555)

    # config housekeeping: CRESET pull-up + button, CDONE pull-up + LED
    s.add(R, "R50", "10k", 160, 640, {"1": "+3V3", "2": "FPGA_CRESET"}, FP_R)
    s.add(SW, "SW1", "RESET", 190, 655, {"1": "FPGA_CRESET", "2": "GND"},
          "Button_Switch_SMD:SW_SPST_CK_RS282G05A3")
    s.add(R, "R52", "10k", 250, 640, {"1": "+3V3", "2": "FPGA_DONE"}, FP_R)
    s.add(R, "R53", "330", 300, 640, {"1": "FPGA_DONE", "2": "DONE_LED"}, FP_R)
    s.add(LED, "D40", "DONE", 300, 660, {"1": "DONE_LED", "2": "GND"},
          "LED_SMD:LED_0603_1608Metric")
    gnd(200, 675, "#PWR44")

    # decoupling: one 100nF per power pin -> 6x +1V2 (core) + 6x +3V3 (I/O).
    # LAYOUT NOTE: place each of these snug against its iCE40 power pin, distributed
    # around the chip; then route pin->cap (short) and a +1V2/+3V3 ring between the
    # caps. Per-pin caps are what make the scattered core rail routable.
    for i, (net, xx) in enumerate([("+1V2", 480), ("+1V2", 540), ("+3V3", 600), ("+3V3", 660)]):
        cap(f"C5{i+1}", "100nF", net, xx, 640)               # C51,C52=+1V2  C53,C54=+3V3
    for i in range(4):
        cap(f"C{70+i}", "100nF", "+1V2", 480 + i * 16, 700)  # C70-C73 -> 6x +1V2 total
    for i in range(4):
        cap(f"C{74+i}", "100nF", "+3V3", 480 + i * 16, 720)  # C74-C77 -> 6x +3V3 total


def build():
    s = Schematic("HardFuzz - FPGA (iCE40HX4K-TQ144)", paper="A2")
    populate(s)
    return s


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(__file__), "..", "fpga.kicad_sch")
    conflicts = build().write(out)
    print("wrote", os.path.normpath(out), "| collisions:", len(conflicts))
