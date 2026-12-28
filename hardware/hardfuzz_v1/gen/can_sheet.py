#!/usr/bin/env python3
"""HardFuzz — CAN sheet.

SN65HVD230 transceiver: logic side (D/R) at 3V3 straight to the FPGA; bus side
(CANH/CANL) to a 3-pos screw terminal. The split-120R termination is behind JP1, a 2x2
header that switches BOTH legs: a fault injector normally taps a bus that is already
terminated, so it ships with no shunts fitted (§10.5). Rs sets slope; Vref (pin 5) open.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from kigen import Schematic

XCVR = "Interface_CAN_LIN:SN65HVD230"   # 1=D 2=GND 3=VCC 4=R 5=Vref 6=CANL 7=CANH 8=Rs
C, R = "Device:C", "Device:R"
TERM = "Connector:Screw_Terminal_01x03"
FP_C = "Capacitor_SMD:C_0402_1005Metric"
FP_R = "Resistor_SMD:R_0402_1005Metric"
FP_R8 = "Resistor_SMD:R_0805_2012Metric"


def populate(s):
    def gnd(x, y, ref): s.add("power:GND", ref, "GND", x, y, {"1": "GND"})

    # transceiver
    s.add(XCVR, "U9", "SN65HVD230", 150, 80,
          {"1": "CAN_TXD", "2": "GND", "3": "+3V3", "4": "CAN_RXD",
           "6": "CANL", "7": "CANH", "8": "CAN_RS"},   # pin 5 Vref: NC
          "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", nc_unused=True, mpn="SN65HVD230DR")
    s.add("power:+3V3", "#PWR11", "+3V3", 150, 45, {"1": "+3V3"})
    gnd(150, 112, "#PWR12")

    # VCC decoupling + Rs slope-control resistor
    s.add(C, "C20", "100nF", 118, 70, {"1": "+3V3", "2": "GND"}, FP_C)
    s.add(R, "R20", "10k", 185, 92, {"1": "CAN_RS", "2": "GND"}, FP_R)   # Rs->GND: slope mode
    gnd(118, 84, "#PWR13")

    # split-120R termination behind a 2x2 jumper (1-2 = CANH leg, 3-4 = CANL leg)
    s.add("Connector_Generic:Conn_02x02_Odd_Even", "JP1", "TERM", 215, 80,
          {"1": "CANH", "2": "CAN_TH", "3": "CANL", "4": "CAN_TL"},
          "Connector_PinHeader_2.54mm:PinHeader_2x02_P2.54mm_Vertical")
    s.add(R, "R21", "60.4R 1%", 245, 60, {"1": "CAN_TH", "2": "CAN_MID"}, FP_R8)
    s.add(R, "R22", "60.4R 1%", 245, 100, {"1": "CAN_MID", "2": "CAN_TL"}, FP_R8)
    s.add(C, "C21", "4.7nF", 265, 80, {"1": "CAN_MID", "2": "GND"}, FP_C)
    gnd(265, 96, "#PWR14")

    # bus screw terminal: CANH / CANL / GND
    s.add(TERM, "J5", "CAN", 300, 80, {"1": "CANH", "2": "CANL", "3": "GND"},
          "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MPT-0,5-3-2.54_1x03_P2.54mm_Horizontal")
