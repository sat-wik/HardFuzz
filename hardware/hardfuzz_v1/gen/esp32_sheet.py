#!/usr/bin/env python3
"""HardFuzz v2 — ESP32-S3 controller + BLE (see ../../docs/HardFuzz_v2_Standalone.md).

The ESP32-S3-WROOM-1 runs the campaign engine and serves results over BLE, replacing
the host PC. It arms the FPGA over the control UART (HOST_TXD/HOST_RXD) and drives the DUT
over a second UART; that one goes through the target-side buffers on the level-shift
sheet, because ESP32 pins are not 5 V tolerant. IO21 can reset the FPGA (drive it
open-drain only) and IO14 reads CDONE. Native USB to J6 for programming and power.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from kigen import Schematic

ESP = "RF_Module:ESP32-S3-WROOM-1"   # 2:3V3 3:EN 27:IO0 13:USB_D- 14:USB_D+ 1/40/41:GND
#   10:IO17 11:IO18 4:IO4 5:IO5 38:IO2 39:IO1(ADC1_CH0) 23:IO21 22:IO14
USBC = "Connector:USB_C_Receptacle_USB2.0_16P"
HDR4 = "Connector_Generic:Conn_01x04"
C, R, LED, SW = "Device:C", "Device:R", "Device:LED", "Switch:SW_Push"
FP_C = "Capacitor_SMD:C_0402_1005Metric"
FP_C6 = "Capacitor_SMD:C_0603_1608Metric"
FP_C8 = "Capacitor_SMD:C_0805_2012Metric"
FP_R = "Resistor_SMD:R_0402_1005Metric"
FP_SW = "Button_Switch_SMD:SW_SPST_CK_RS282G05A3"


def populate(s):
    def gnd(x, y, ref): s.add("power:GND", ref, "GND", x, y, {"1": "GND"})
    def rail(net, x, y, ref): s.add(f"power:{net}", ref, net, x, y, {"1": net})
    def cap(ref, val, net, x, y, fp=FP_C, **k):
        s.add(C, ref, val, x, y, {"1": net, "2": "GND"}, fp, **k)

    # ---------------- ESP32-S3-WROOM-1 ----------------
    s.add(ESP, "U12", "ESP32-S3-WROOM-1", 150, 120, {
        "2": "+3V3", "1": "GND", "40": "GND", "41": "GND",
        "3": "ESP_EN", "27": "ESP_IO0",
        "13": "ESP_USB_DN", "14": "ESP_USB_DP",
        "10": "HOST_TXD", "11": "HOST_RXD",      # UART1 -> FPGA ctrl_regs (arm faults)
        "4": "DUT_TXD", "5": "DUT_RXD",          # UART2 -> DUT, via U13/U10
        "23": "FPGA_CRESET", "22": "FPGA_DONE",
        "39": "VREF_SENSE",                       # IO1/ADC1_CH0 -> target VREF / 4
        "38": "ESP_STAT"},                        # IO2 -> BLE/activity LED
        "RF_Module:ESP32-S3-WROOM-1", nc_unused=True, mpn="ESP32-S3-WROOM-1-N8")
    rail("+3V3", 120, 55, "#PWR50")
    gnd(150, 175, "#PWR51")
    cap("C60", "22uF", "+3V3", 90, 70, FP_C8, mpn="GRM21BR61A226ME51L")
    cap("C61", "100nF", "+3V3", 108, 70)
    # keep both UART lines idle while the ESP32 is in reset or blank
    s.add(R, "R69", "10k", 60, 150, {"1": "+3V3", "2": "DUT_TXD"}, FP_R)
    s.add(R, "R37", "10k", 75, 150, {"1": "+3V3", "2": "HOST_TXD"}, FP_R)

    # ---- EN (chip enable): pull-up + RC + reset button ----
    s.add(R, "R60", "10k", 90, 95, {"1": "+3V3", "2": "ESP_EN"}, FP_R)
    cap("C62", "1uF", "ESP_EN", 75, 110)
    s.add(SW, "SW2", "RST", 95, 130, {"1": "ESP_EN", "2": "GND"}, FP_SW)

    # ---- IO0 (boot): pull-up + boot button ----
    s.add(R, "R61", "10k", 205, 95, {"1": "+3V3", "2": "ESP_IO0"}, FP_R)
    s.add(SW, "SW3", "BOOT", 205, 130, {"1": "ESP_IO0", "2": "GND"}, FP_SW)

    # ---- BLE / status LED ----
    s.add(R, "R62", "100R", 205, 155, {"1": "ESP_STAT", "2": "ESP_LED_A"}, FP_R)
    s.add(LED, "D50", "BLE", 205, 172, {"1": "GND", "2": "ESP_LED_A"},
          "LED_SMD:LED_0603_1608Metric")

    # ---- USB-C (native USB: programming + power) ----
    s.add(USBC, "J6", "USB-C", 300, 100, {
        "A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND", "SH": "GND",
        "A4": "VBUS_ESP", "A9": "VBUS_ESP", "B4": "VBUS_ESP", "B9": "VBUS_ESP",
        "A5": "ESP_CC1", "B5": "ESP_CC2",
        "A6": "ESP_USB_DP", "B6": "ESP_USB_DP",
        "A7": "ESP_USB_DN", "B7": "ESP_USB_DN"},
        "Connector_USB:USB_C_Receptacle_GCT_USB4085", nc_unused=True, mpn="USB4085-GF-A")
    gnd(300, 165, "#PWR53")
    s.add(R, "R63", "5.1k", 260, 80, {"1": "ESP_CC1", "2": "GND"}, FP_R)
    s.add(R, "R64", "5.1k", 272, 80, {"1": "ESP_CC2", "2": "GND"}, FP_R)
    cap("C63", "1uF", "VBUS_ESP", 340, 80, FP_C6, mpn="CL10B105KA8NNNC")
    s.add("Device:D_TVS", "D32", "SMAJ5.0A", 355, 80, {"1": "VBUS_ESP", "2": "GND"},
          "Diode_SMD:D_SMA", mpn="SMAJ5.0A")
    s.add("Device:D_Schottky", "D34", "B240A", 372, 55, {"1": "VBUS_OR", "2": "VBUS_ESP"},
          "Diode_SMD:D_SMA", mpn="B240A-13-F")
    rail("+5V", 355, 40, "#PWR52")
    s.add(R, "R59", "4.7k", 385, 80, {"1": "VBUS_ESP", "2": "GND"}, FP_R)    # bleeder
    cap("C101", "100nF", "+5V", 385, 130)                     # pin 5 on +5V: see D30
    s.add("Power_Protection:USBLC6-2SC6", "D35", "USBLC6-2SC6", 360, 130,
          {"1": "ESP_USB_DP", "6": "ESP_USB_DP", "3": "ESP_USB_DN", "4": "ESP_USB_DN",
           "5": "+5V", "2": "GND"}, "Package_TO_SOT_SMD:SOT-23-6", mpn="USBLC6-2SC6")

    # ---- DUT UART header, at VREF level. VREF is on it so that a CAN hookup (J5 + J7
    #      only) still powers the target side of the buffers ----
    s.add(HDR4, "J7", "DUT", 420, 130,
          {"1": "DUT_TXD_B", "2": "DUT_RXD_B", "3": "GND", "4": "VREF_IN"},
          "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical")
    s.add("Power_Protection:TPD2E2U06DCK", "D22", "TPD2E2U06", 450, 130,
          {"1": "DUT_TXD_B", "2": "DUT_RXD_B", "3": "GND"},
          "Package_TO_SOT_SMD:SOT-323_SC-70", mpn="TPD2E2U06DCKR")
