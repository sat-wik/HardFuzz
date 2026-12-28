#!/usr/bin/env python3
"""HardFuzz — power tree sheet, defined as code.

+5V (diode-ORed from the two USB-C ports, see usb_sheet/esp32_sheet) feeds two bucks:

  U7 TLV62566 -> +1V2 (iCE40 core), always on, power-good output
  U6 TLV62569 -> +3V3, enabled by U7's power-good

The iCE40 wants its 1.2 V core up BEFORE 3.3 V, and no rail faster than 10 V/ms, so the
order matters: U7 runs straight from +5V and gates U6. The TLV62569's 800 us soft start
gives about 4 V/ms; the TLV62566 (250 us) would break the limit on 3.3 V. The two parts
share a pinout except pin 1: PG on the 62566, EN on the 62569. Do not swap them.

Capacitors are 0805 because a 22 uF 0402 keeps only about a fifth of its value at 3.3 V.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from kigen import Schematic

BUCK_PG = "Regulator_Switching:TLV62566DBVx"   # 1=PG 2=GND 3=SW 4=VIN 5=FB
BUCK_EN = "Regulator_Switching:TLV62569DBV"    # 1=EN 2=GND 3=SW 4=VIN 5=FB
C, R, IND, LED = "Device:C", "Device:R", "Device:L", "Device:LED"
FP_C = "Capacitor_SMD:C_0402_1005Metric"
FP_C8 = "Capacitor_SMD:C_0805_2012Metric"
FP_R = "Resistor_SMD:R_0402_1005Metric"
FP_L = "Inductor_SMD:L_Coilcraft_XAL4020-XXX"
FP_SOT = "Package_TO_SOT_SMD:SOT-23-5"
MPN_22U = "GRM21BR61A226ME51L"
MPN_4U7 = "CL21A475KAQNNNE"
MPN_L = "XAL4020-222MEC"


def populate(s):
    def rail(net, x, y, ref):        # rail flag / power symbol
        s.add(f"power:{net}", ref, net, x, y, {"1": net})

    def gnd(x, y, ref):
        s.add("power:GND", ref, "GND", x, y, {"1": "GND"})

    # ---------------- +5V (ORed USB VBUS) ----------------
    # USB allows 10 uF on VBUS at plug-in: C1 + C2 + one port's 1 uF stays around that.
    # R7 damps cable ringing on hot-plug; without it +5V can pass U6's 6 V absolute maximum.
    s.add(R, "R7", "0.22R", 40, 60, {"1": "VBUS_OR", "2": "+5V"},
          "Resistor_SMD:R_1206_3216Metric", mpn="ERJ-8BQFR22V")
    rail("+5V", 40, 40, "#PWR01")
    s.add("power:PWR_FLAG", "#FLG01", "PWR_FLAG", 60, 40, {"1": "+5V"})
    gnd(47, 95, "#PWR02")
    # rails driven through an inductor (or a connector, for GND) need an explicit flag
    for i, net in enumerate(["+3V3", "+1V2", "GND"]):
        s.add("power:PWR_FLAG", f"#FLG{2+i:02d}", "PWR_FLAG", 200 + i * 20, 130, {"1": net})

    # ---------------- +1V2 buck (U7) — iCE40 core, first up ----------------
    x = 130                          # Vout = 0.6*(1 + R3/R4) = 1.2 V
    rail("+1V2", x, 40, "#PWR05")
    s.add(BUCK_PG, "U7", "TLV62566", x, 80, {"4": "+5V", "2": "GND", "3": "SW_1V2",
                                             "5": "FB_1V2", "1": "PG_1V2"},
          FP_SOT, mpn="TLV62566DBVR")
    s.add(C, "C2", "4.7uF", 60, 75, {"1": "+5V", "2": "GND"}, FP_C8, mpn=MPN_4U7)
    s.add(C, "C10", "100nF", 75, 75, {"1": "+5V", "2": "GND"}, FP_C)
    s.add(IND, "L2", "2.2uH", x + 28, 58, {"1": "SW_1V2", "2": "+1V2"}, FP_L, mpn=MPN_L)
    s.add(C, "C5", "22uF", x + 28, 92, {"1": "+1V2", "2": "GND"}, FP_C8, mpn=MPN_22U)
    s.add(C, "C6", "22uF", x + 43, 92, {"1": "+1V2", "2": "GND"}, FP_C8, mpn=MPN_22U)
    s.add(R, "R3", "100k 1%", x + 58, 72, {"1": "+1V2", "2": "FB_1V2"}, FP_R)
    s.add(R, "R4", "100k 1%", x + 58, 92, {"1": "FB_1V2", "2": "GND"}, FP_R)
    s.add(R, "R5", "100k", x + 75, 72, {"1": "+5V", "2": "PG_1V2"}, FP_R)
    gnd(x, 108, "#PWR06")

    # ---------------- +3V3 buck (U6) — enabled by 1V2 power-good ----------------
    x = 260                          # Vout = 0.6*(1 + R1/R2) = 3.25 V
    rail("+3V3", x, 40, "#PWR03")
    s.add(BUCK_EN, "U6", "TLV62569", x, 80, {"4": "+5V", "2": "GND", "3": "SW_3V3",
                                             "5": "FB_3V3", "1": "PG_1V2"},
          FP_SOT, mpn="TLV62569DBVR")
    s.add(C, "C1", "4.7uF", 30, 75, {"1": "+5V", "2": "GND"}, FP_C8, mpn=MPN_4U7)
    s.add(C, "C9", "100nF", 45, 75, {"1": "+5V", "2": "GND"}, FP_C)
    s.add(IND, "L1", "2.2uH", x + 28, 58, {"1": "SW_3V3", "2": "+3V3"}, FP_L, mpn=MPN_L)
    s.add(C, "C3", "22uF", x + 28, 92, {"1": "+3V3", "2": "GND"}, FP_C8, mpn=MPN_22U)
    s.add(C, "C4", "22uF", x + 43, 92, {"1": "+3V3", "2": "GND"}, FP_C8, mpn=MPN_22U)
    s.add(R, "R1", "100k 1%", x + 58, 72, {"1": "+3V3", "2": "FB_3V3"}, FP_R)
    s.add(R, "R2", "22.6k 1%", x + 58, 92, {"1": "FB_3V3", "2": "GND"}, FP_R)
    gnd(x, 108, "#PWR04")

    # ---------------- power LED + bring-up test points ----------------
    s.add(R, "R6", "330", 40, 130, {"1": "+3V3", "2": "PWR_LED_A"}, FP_R)
    s.add(LED, "D1", "PWR", 60, 130, {"1": "GND", "2": "PWR_LED_A"},
          "LED_SMD:LED_0603_1608Metric")
    for i, net in enumerate(["+5V", "+3V3", "+1V2", "PG_1V2", "GND", "GND"]):
        s.add("Connector:TestPoint", f"TP{i+1}", net, 90 + i * 20, 130, {"1": net},
              "TestPoint:TestPoint_Pad_D1.5mm")
