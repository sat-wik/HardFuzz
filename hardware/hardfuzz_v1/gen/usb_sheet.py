#!/usr/bin/env python3
"""HardFuzz — USB + FT2232H + config flash.

FT2232HQ channel A is the FPGA programmer, wired the way iceprog and
openFPGALoader (-b ice40_generic) expect: ADBUS0 SCK, 1 MOSI, 2 MISO, 4 CS, 6 CDONE,
7 CRESET. (The iCE40 has no JTAG.) Channel B is the PC host UART to the FPGA.

U14 is a bus switch that joins the FT2232 to the flash only while CRESET is low. The
FT2232 idles with those pins driven, so without it it fights the FPGA during boot.
74LVC125 is used as the symbol because the pinout is identical; the PART must be the
SN74CBTLV3125 switch: a real '125 buffer drives MISO the wrong way.

VPHY and VPLL are 3.3 V inputs (via ferrites); only VCORE runs from the 1.8 V VREGOUT.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from kigen import Schematic

FT = "Interface_USB:FT2232HQ"
USBC = "Connector:USB_C_Receptacle_USB2.0_16P"
ESD = "Power_Protection:USBLC6-2SC6"
XTAL = "Device:Crystal_GND24"
FLASH = "Memory_Flash:MX25L3233FM2"      # 8-pin, 200 mil body
SWITCH = "74xx:74LVC125"
FB_MPN = "BLM18KG601SN1D"
C, R, FB = "Device:C", "Device:R", "Device:FerriteBead"
FP_C = "Capacitor_SMD:C_0402_1005Metric"
FP_C6 = "Capacitor_SMD:C_0603_1608Metric"
FP_C8 = "Capacitor_SMD:C_0805_2012Metric"
FP_R = "Resistor_SMD:R_0402_1005Metric"


def populate(s):
    def gnd(x, y, ref): s.add("power:GND", ref, "GND", x, y, {"1": "GND"})
    def rail(net, x, y, ref): s.add(f"power:{net}", ref, net, x, y, {"1": net})
    def cap(ref, val, net, x, y, fp=FP_C, **k):
        s.add(C, ref, val, x, y, {"1": net, "2": "GND"}, fp, **k)
    def flag(ref, net, x, y): s.add("power:PWR_FLAG", ref, "PWR_FLAG", x, y, {"1": net})

    # ---------------- FT2232HQ ----------------
    s.add(FT, "U2", "FT2232HQ", 150, 120, {
        # power
        "50": "+3V3", "49": "VDDCORE_FT", "12": "VDDCORE_FT", "37": "VDDCORE_FT", "64": "VDDCORE_FT",
        "4": "FT_VPHY", "9": "FT_VPLL", "6": "FT_REF",
        "20": "+3V3", "31": "+3V3", "42": "+3V3", "56": "+3V3",
        # grounds (incl AGND, thermal pad 65)
        "1": "GND", "5": "GND", "10": "GND", "11": "GND", "15": "GND", "25": "GND",
        "35": "GND", "47": "GND", "51": "GND", "65": "GND",
        # USB + housekeeping
        "7": "USB_DN", "8": "USB_DP", "14": "FT_RESET", "13": "GND",
        "2": "FT_OSCI", "3": "FT_OSCO",
        # channel A -> flash / FPGA config
        "16": "FT_SCK", "17": "FT_MOSI", "18": "FT_MISO", "21": "FT_CS",
        "23": "FT_CDONE", "24": "FT_CRESET",
        # channel B -> host UART (v1 PC flow)
        "38": "FT_UART_TX", "39": "FT_UART_RX",
        # descriptor EEPROM
        "61": "FT_EEDATA", "62": "FT_EECLK", "63": "FT_EECS"},
        "Package_DFN_QFN:QFN-64-1EP_9x9mm_P0.5mm_EP4.35x4.35mm",
        nc_unused=True, mpn="FT2232HQ-REEL")
    rail("+3V3", 60, 205, "#PWR30")
    gnd(150, 200, "#PWR31")
    # decoupling: one 100nF per supply pin (assignment is in board_layout.py)
    cap("C40", "10uF", "+3V3", 40, 215, FP_C8, mpn="GRM21BR61C106KE15L")
    for i, ref in enumerate(["C41", "C90", "C91", "C92", "C93"]):
        cap(ref, "100nF", "+3V3", 55 + i * 14, 215)
    cap("C42", "4.7uF", "VDDCORE_FT", 130, 215, FP_C6)
    for i, ref in enumerate(["C43", "C88", "C89"]):
        cap(ref, "100nF", "VDDCORE_FT", 148 + i * 18, 215)
    # PHY / PLL supplies: 3.3 V through ferrites
    s.add(FB, "FB1", "600R@100MHz", 210, 215, {"1": "+3V3", "2": "FT_VPHY"},
          "Inductor_SMD:L_0603_1608Metric", mpn=FB_MPN)
    cap("C94", "4.7uF", "FT_VPHY", 226, 215, FP_C6); cap("C95", "100nF", "FT_VPHY", 242, 215)
    s.add(FB, "FB2", "600R@100MHz", 262, 215, {"1": "+3V3", "2": "FT_VPLL"},
          "Inductor_SMD:L_0603_1608Metric", mpn=FB_MPN)
    cap("C96", "4.7uF", "FT_VPLL", 278, 215, FP_C6); cap("C97", "100nF", "FT_VPLL", 294, 215)
    flag("#FLG30", "FT_VPHY", 226, 240); flag("#FLG31", "FT_VPLL", 278, 240)
    s.add(R, "R46", "12k 1%", 40, 100, {"1": "FT_REF", "2": "GND"}, FP_R, mpn="RC0402FR-0712KL")
    # RESET# from the port's own VBUS: the chip sleeps when only the ESP32 port is plugged in
    s.add(R, "R40", "4.7k", 205, 90, {"1": "VBUS_FT", "2": "FT_RESET"}, FP_R)
    s.add(R, "R45", "7.5k", 205, 115, {"1": "FT_RESET", "2": "GND"}, FP_R)
    cap("C49", "1uF", "FT_RESET", 218, 115)

    # descriptor EEPROM: product string + serial, so host software can find the board
    s.add("Memory_EEPROM:93LCxxBxxOT", "U15", "93LC56B", 60, 60, {
        "1": "FT_EEDO", "2": "GND", "3": "FT_EEDATA", "4": "FT_EECLK", "5": "FT_EECS", "6": "+3V3"},
        "Package_TO_SOT_SMD:SOT-23-6", mpn="93LC56BT-I/OT")
    s.add(R, "R80", "2.2k", 90, 55, {"1": "FT_EEDO", "2": "FT_EEDATA"}, FP_R)
    s.add(R, "R81", "10k", 102, 55, {"1": "+3V3", "2": "FT_EEDO"}, FP_R)
    cap("C98", "100nF", "+3V3", 30, 60)

    # ---------------- 12 MHz crystal (18 pF CL -> 27 pF each side) ----------------
    s.add(XTAL, "Y2", "12MHz", 90, 160, {"1": "FT_OSCI", "3": "FT_OSCO", "2": "GND", "4": "GND"},
          "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm", mpn="ABM8-12.000MHZ-B2-T")
    cap("C45", "27pF", "FT_OSCI", 60, 170); cap("C46", "27pF", "FT_OSCO", 75, 170)

    # ---------------- USB-C + ESD ----------------
    s.add(USBC, "J1", "USB-C", 300, 110, {
        "A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND", "SH": "GND",
        "A4": "VBUS_FT", "A9": "VBUS_FT", "B4": "VBUS_FT", "B9": "VBUS_FT",
        "A5": "CC1", "B5": "CC2", "A6": "USB_DP", "B6": "USB_DP",
        "A7": "USB_DN", "B7": "USB_DN"},
        "Connector_USB:USB_C_Receptacle_GCT_USB4085",
        nc_unused=True, mpn="USB4085-GF-A")   # SBU unused
    gnd(300, 175, "#PWR33")
    s.add(R, "R41", "5.1k", 260, 90, {"1": "CC1", "2": "GND"}, FP_R)
    s.add(R, "R42", "5.1k", 272, 90, {"1": "CC2", "2": "GND"}, FP_R)
    cap("C47", "1uF", "VBUS_FT", 340, 90, FP_C6, mpn="CL10B105KA8NNNC")
    s.add("Device:D_TVS", "D31", "SMAJ5.0A", 355, 90, {"1": "VBUS_FT", "2": "GND"},
          "Diode_SMD:D_SMA", mpn="SMAJ5.0A")
    # Schottky OR: the two USB ports can never back-feed each other's host
    s.add("Device:D_Schottky", "D33", "B240A", 372, 60, {"1": "VBUS_OR", "2": "VBUS_FT"},
          "Diode_SMD:D_SMA", mpn="B240A-13-F")
    rail("+5V", 250, 175, "#PWR32")
    s.add(R, "R49", "4.7k", 385, 90, {"1": "VBUS_FT", "2": "GND"}, FP_R)     # bleeder
    # pin 5 goes to +5V, not VBUS: from VBUS, the D+ pull-up of a board powered by the
    # other port leaks through the array and a USB-C host sees VBUS already present
    cap("C100", "100nF", "+5V", 250, 150)
    s.add(ESD, "D30", "USBLC6-2SC6", 230, 150,
          {"1": "USB_DP", "6": "USB_DP", "3": "USB_DN", "4": "USB_DN",
           "5": "+5V", "2": "GND"}, "Package_TO_SOT_SMD:SOT-23-6", mpn="USBLC6-2SC6")

    # ---------------- config flash (iCE40 boot) ----------------
    s.add(FLASH, "U3", "MX25L3233F", 440, 120, {
        "1": "FLASH_CS", "2": "FLASH_MISO", "3": "+3V3", "4": "GND",
        "5": "FLASH_MOSI", "6": "FLASH_SCK", "7": "+3V3", "8": "+3V3"},
        "Package_SO:SOIC-8_5.3x5.3mm_P1.27mm", mpn="MX25L3233FM2I-08G")
    rail("+3V3", 440, 70, "#PWR34")
    gnd(440, 165, "#PWR35")
    s.add(R, "R43", "10k", 475, 95, {"1": "+3V3", "2": "FLASH_CS"}, FP_R)
    s.add(R, "R44", "10k", 487, 95, {"1": "+3V3", "2": "FLASH_SCK"}, FP_R)
    cap("C48", "100nF", "+3V3", 405, 95)

    # ---------------- FT2232 <-> flash bus switch, closed only while CRESET is low ------
    sw = {"1": "FPGA_CRESET", "4": "FPGA_CRESET", "10": "FPGA_CRESET", "13": "FPGA_CRESET",
          "2": "FT_SCK", "3": "FLASH_SCK", "5": "FT_MOSI", "6": "FLASH_MOSI",
          "9": "FT_MISO", "8": "FLASH_MISO", "12": "FT_CS", "11": "FLASH_CS",
          "7": "GND", "14": "+3V3"}
    for u in range(1, 6):
        s.add(SWITCH, "U14", "SN74CBTLV3125", 540, 60 + 30 * u, sw,
              "Package_SO:TSSOP-14_4.4x5mm_P0.65mm", unit=u, mpn="SN74CBTLV3125PWR")
    cap("C99", "100nF", "+3V3", 575, 215)
    s.add(R, "R47", "470", 475, 190, {"1": "FT_CRESET", "2": "FPGA_CRESET"}, FP_R)
    s.add(R, "R48", "1k", 490, 190, {"1": "FT_CDONE", "2": "FPGA_DONE"}, FP_R)

    # ---------------- fallback programming header (not fitted) ----------------
    s.add("Connector_Generic:Conn_01x08", "J8", "CONFIG", 440, 220, {
        "1": "+3V3", "2": "GND", "3": "FLASH_SCK", "4": "FLASH_MOSI", "5": "FLASH_MISO",
        "6": "FLASH_CS", "7": "FPGA_CRESET", "8": "FPGA_DONE"},
        "Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical", dnp=True)
