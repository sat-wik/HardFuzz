#!/usr/bin/env python3
"""HardFuzz — target-side buffers + connectors.

The target runs at VREF (3.3-5 V, supplied by the target). Three kinds of line cross over:

  U10  SN74LVC8T245, DIR low : target -> FPGA inputs
  U13  SN74LVC8T245, DIR high: FPGA -> target outputs
  U16  SN74LVC1T45           : SPI MISO, released when SPI_MISO_OE is low
  Q1/Q2 BSS138               : I2C, truly open-drain so clock stretching gets a solid low

This replaces the TXS0108E, which needs VCCA <= VCCB at all times; a target rail at
3.2 V against our 3.25 V breaks that. These parts take either supply in any order and go
hi-Z if VREF is absent. LS_OE_N comes from CDONE (FPGA sheet), so nothing drives the
target until the FPGA is configured.

Both sides of the SPI/UART path reach the FPGA (§10.4): SPI_*/UART_TRX/UART2_TX face the
target's MCU, SPIO_*/UART_TTX/UART2_RX face its peripheral, for inline interposing.
Series 100R packs on every line limit fault current if something is plugged in wrong.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from kigen import Schematic

BUF8 = "Logic_LevelTranslator:SN74LVC8T245"   # 1 VCCA 2 DIR 3-10 A1-A8 11-13 GND
#                                               14-21 B8-B1 22 /OE 23,24 VCCB
BUF1 = "Logic_LevelTranslator:SN74LVC1T45DBV"  # 1 VCCA 2 GND 3 A 4 B 5 DIR 6 VCCB
PACK = "Device:R_Pack04"                       # 1-8 2-7 3-6 4-5
FET = "Transistor_FET:BSS138"                  # 1 G 2 S 3 D
C, R, TVS = "Device:C", "Device:R", "Device:D_TVS"
QWIIC = "Connector_Generic:Conn_01x04"
HDR20 = "Connector_Generic:Conn_02x10_Odd_Even"
FP_C = "Capacitor_SMD:C_0402_1005Metric"
FP_C6 = "Capacitor_SMD:C_0603_1608Metric"
FP_R = "Resistor_SMD:R_0402_1005Metric"
FP_RN = "Resistor_SMD:R_Array_Convex_4x0603"
FP_BUF8 = "Package_SO:TSSOP-24_4.4x7.8mm_P0.65mm"

# channel order A1..A8: the first four idle low, the last four idle high (RN6 / RN5)
INPUTS = ["SPI_SCLK", "SPI_MOSI", "SPIO_MISO", "TRIG_IN",
          "SPI_CS", "UART_TRX", "UART2_RX", "DUT_RXD"]
OUTPUTS = ["SPIO_SCLK", "SPIO_MOSI", "SPIO_CS", "UART_TTX",
           "UART2_TX", "TRIG_OUT", "DUT_TXD"]


def populate(s):
    def gnd(x, y, ref): s.add("power:GND", ref, "GND", x, y, {"1": "GND"})
    def rail(net, x, y, ref): s.add(f"power:{net}", ref, net, x, y, {"1": net})
    def cap(ref, val, net, x, y, fp=FP_C, **k):
        s.add(C, ref, val, x, y, {"1": net, "2": "GND"}, fp, **k)

    def buf8(ref, x, y, sigs, dir_net, suffix):
        nets = {"1": "+3V3", "2": dir_net, "11": "GND", "12": "GND", "13": "GND",
                "22": "LS_OE_N", "23": "VREF", "24": "VREF"}
        for i in range(8):
            if i < len(sigs):
                nets[str(3 + i)] = sigs[i]
                nets[str(21 - i)] = sigs[i] + suffix
            else:
                nets[str(3 + i)] = "GND"               # unused input tied off, B side open
        s.add(BUF8, ref, "SN74LVC8T245", x, y, nets, FP_BUF8, nc_unused=True,
              mpn="SN74LVC8T245PWR")

    def pack(ref, val, x, y, left, right, mpn):
        nets = {str(i + 1): n for i, n in enumerate(left)}
        nets.update({str(8 - i): n for i, n in enumerate(right)})
        s.add(PACK, ref, val, x, y, nets, FP_RN, mpn=mpn)

    # ---- buffers ----  (_BI = buffer side of a series resistor, _B = connector side)
    buf8("U10", 100, 110, INPUTS, "GND", "_BI")
    buf8("U13", 100, 200, OUTPUTS, "+3V3", "_BI")
    s.add(BUF1, "U16", "SN74LVC1T45", 100, 265, {
        "1": "+3V3", "2": "GND", "3": "SPI_MISO_A", "4": "SPI_MISO_BI", "5": "SPI_MISO_OE",
        "6": "VREF"}, "Package_TO_SOT_SMD:SOT-23-6", mpn="SN74LVC1T45DBVR")
    # U16 has no off state: with DIR low it drives back towards the FPGA, so the FPGA pin
    # must be hi-Z whenever SPI_MISO_OE is low. R79 limits the current if it is not.
    s.add(R, "R79", "330", 60, 265, {"1": "SPI_MISO", "2": "SPI_MISO_A"}, FP_R)
    # 4.7k, not 10k: the unconfigured iCE40's own pull-ups would beat 10k. Same for
    # TRIG_OUT, which would otherwise pulse high at every FPGA boot.
    s.add(R, "R82", "4.7k", 45, 280, {"1": "TRIG_OUT", "2": "GND"}, FP_R)
    s.add(R, "R83", "10k", 30, 280, {"1": "TRIG_IN", "2": "GND"}, FP_R)
    s.add(R, "R78", "4.7k", 60, 280, {"1": "SPI_MISO_OE", "2": "GND"}, FP_R)
    s.add(R, "R30", "10k", 60, 60, {"1": "+3V3", "2": "LS_OE_N"}, FP_R)
    s.add(R, "R68", "10k", 45, 60, {"1": "+3V3", "2": "DUT_RXD"}, FP_R)
    rail("+3V3", 60, 40, "#PWR20"); gnd(100, 300, "#PWR21")
    for ref, net, x in [("C30", "+3V3", 30), ("C31", "VREF", 45), ("C34", "+3V3", 60),
                        ("C35", "VREF", 75), ("C36", "+3V3", 90), ("C37", "VREF", 105)]:
        cap(ref, "100nF", net, x, 330)

    # ---- series + pull packs ----
    b = lambda names, sfx: [n + sfx for n in names]
    m100, m100k = "CAY16-1000F4LF", "CAY16-1003F4LF"
    pack("RN1", "100R", 180, 90, b(INPUTS[:4], "_BI"), b(INPUTS[:4], "_B"), m100)
    pack("RN2", "100R", 180, 120, b(INPUTS[4:], "_BI"), b(INPUTS[4:], "_B"), m100)
    outs = OUTPUTS + ["SPI_MISO"]
    pack("RN3", "100R", 180, 190, b(outs[:4], "_BI"), b(outs[:4], "_B"), m100)
    pack("RN4", "100R", 180, 220, b(outs[4:], "_BI"), b(outs[4:], "_B"), m100)
    pack("RN6", "100k", 230, 90, b(INPUTS[3::-1], "_BI"), ["GND"] * 4, m100k)
    pack("RN5", "100k", 230, 120, b(INPUTS[:3:-1], "_BI"), ["VREF"] * 4, m100k)

    # idle levels on the target side while the FPGA is not configured
    pack("RN7", "100k", 290, 90, ["SPIO_CS_BI", "UART_TTX_BI", "UART2_TX_BI", "DUT_TXD_BI"],
         ["VREF"] * 4, m100k)
    pack("RN8", "100k", 290, 120, ["SPIO_SCLK_BI", "SPIO_MOSI_BI", "TRIG_OUT_BI",
                                   "SPI_MISO_BI"], ["GND"] * 4, m100k)

    # ---- I2C: open-drain FET shifters, both sides pulled up ----
    s.add(FET, "Q1", "BSS138", 230, 190, {"1": "+3V3", "2": "I2C_SCL", "3": "I2C_SCL_B"},
          "Package_TO_SOT_SMD:SOT-23", mpn="BSS138")
    s.add(FET, "Q2", "BSS138", 230, 225, {"1": "+3V3", "2": "I2C_SDA", "3": "I2C_SDA_B"},
          "Package_TO_SOT_SMD:SOT-23", mpn="BSS138")
    s.add(R, "R35", "4.7k", 255, 180, {"1": "+3V3", "2": "I2C_SCL"}, FP_R)
    s.add(R, "R36", "4.7k", 270, 180, {"1": "+3V3", "2": "I2C_SDA"}, FP_R)
    # target-side pull-ups; cut JP2/JP3 if the bus already has its own
    s.add(R, "R31", "4.7k", 255, 220, {"1": "I2C_SCL_B", "2": "I2C_PU_SCL"}, FP_R)
    s.add(R, "R32", "4.7k", 270, 220, {"1": "I2C_SDA_B", "2": "I2C_PU_SDA"}, FP_R)
    for ref, net, y in [("JP2", "I2C_PU_SCL", 255), ("JP3", "I2C_PU_SDA", 270)]:
        s.add("Jumper:SolderJumper_2_Bridged", ref, "PU", 262, y, {"1": "VREF", "2": net},
              "Jumper:SolderJumper-2_P1.3mm_Bridged_RoundedPad1.0x1.5mm")

    # ---- VREF input: resettable fuse, clamp, bulk, bleeder, ADC sense (/4) ----
    s.add("Device:Polyfuse", "F1", "120mA", 310, 40, {"1": "VREF_IN", "2": "VREF"},
          "Fuse:Fuse_1206_3216Metric", mpn="MF-NSMF012/48X-2")
    s.add(TVS, "D20", "SMAJ5.0A", 330, 60, {"1": "VREF", "2": "GND"},
          "Diode_SMD:D_SMA", mpn="SMAJ5.0A")
    cap("C32", "1uF", "VREF", 345, 60, FP_C6, mpn="CL10B105KA8NNNC")
    # 2.2k so VREF cannot be lifted to a valid level through the I2C pull-ups alone
    s.add(R, "R39", "2.2k", 360, 60, {"1": "VREF", "2": "GND"}, FP_R)
    # /4 keeps the pin out of the ESP32's restricted 1.6 V start-up band
    s.add(R, "R33", "300k 1%", 380, 45, {"1": "VREF", "2": "VREF_SENSE"}, FP_R)
    s.add(R, "R34", "100k 1%", 380, 70, {"1": "VREF_SENSE", "2": "GND"}, FP_R)
    cap("C33", "100nF", "VREF_SENSE", 395, 70)
    gnd(345, 90, "#PWR22")
    s.add("power:PWR_FLAG", "#FLG20", "PWR_FLAG", 365, 95, {"1": "VREF"})   # target-supplied

    # ---- Qwiic / STEMMA I2C (GND, VREF, SDA, SCL) + ESD ----
    s.add(QWIIC, "J2", "Qwiic", 330, 180,
          {"1": "GND", "2": "VREF_IN", "3": "I2C_SDA_B", "4": "I2C_SCL_B"},
          "Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal")
    s.add("Power_Protection:TPD2E2U06DCK", "D21", "TPD2E2U06", 330, 215,
          {"1": "I2C_SCL_B", "2": "I2C_SDA_B", "3": "GND"},
          "Package_TO_SOT_SMD:SOT-323_SC-70", mpn="TPD2E2U06DCKR")

    # Both 2x10 headers: a plug turned round maps pin n to 21-n. The pinouts keep VREF off
    # GND in that case, and keep VREF on pin 9 of both so swapped cables do no harm.
    # ---- bus breakout header (signals odd, GND mostly even) ----
    s.add(HDR20, "J3", "BUS", 420, 130, {
        "1": "SPI_SCLK_B", "3": "SPI_MOSI_B", "5": "SPI_MISO_B", "7": "SPI_CS_B",
        "9": "VREF_IN", "11": "I2C_SDA_B", "13": "UART_TTX_B", "15": "UART_TRX_B",
        "17": "TRIG_OUT_B", "12": "TRIG_IN_B", "19": "I2C_SCL_B",
        "2": "GND", "4": "GND", "6": "GND", "8": "GND", "10": "GND",
        "14": "GND", "16": "GND", "18": "GND", "20": "GND"},
        "Connector_PinHeader_2.54mm:PinHeader_2x10_P2.54mm_Vertical")

    # ---- keyed inline SPI/UART header: pins 1-10 to the MCU, 11-20 to the peripheral ----
    s.add(HDR20, "J4", "SPI/UART", 420, 220, {
        "1": "SPI_SCLK_B", "2": "GND", "3": "SPI_MOSI_B", "4": "SPI_MISO_B",
        "5": "SPI_CS_B", "6": "GND", "7": "UART_TRX_B", "8": "UART2_TX_B",
        "9": "VREF_IN", "10": "GND",
        "11": "GND", "12": "SPIO_SCLK_B", "13": "SPIO_MOSI_B", "14": "SPIO_MISO_B",
        "15": "SPIO_CS_B", "16": "TRIG_OUT_B", "17": "UART_TTX_B", "18": "UART2_RX_B",
        "19": "GND", "20": "TRIG_IN_B"},
        "Connector_IDC:IDC-Header_2x10_P2.54mm_Vertical")
