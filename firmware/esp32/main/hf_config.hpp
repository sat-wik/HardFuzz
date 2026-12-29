// hf_config.hpp — board pin map + BLE UUIDs for the HardFuzz v2 ESP32-S3 controller.
// Pin numbers match hardware/hardfuzz_v1/gen/esp32_sheet.py (ESP32-S3-WROOM-1 IO assignments).
#pragma once
#include "driver/gpio.h"
#include "driver/uart.h"
#include "hal/adc_types.h"
#include "host/ble_uuid.h"

namespace hf {

// ---- UART to the FPGA ctrl_regs (schematic nets HOST_TXD / HOST_RXD) ----
constexpr uart_port_t FPGA_UART = UART_NUM_1;
constexpr int  FPGA_TX   = 17;    // ESP IO17 -> HOST_TXD -> FPGA uart_rx
constexpr int  FPGA_RX   = 18;    // ESP IO18 <- HOST_RXD <- FPGA uart_tx
constexpr int  FPGA_BAUD = 115200;

// ---- UART to the DUT (schematic nets DUT_TXD / DUT_RXD, header J7) ----
constexpr uart_port_t DUT_UART = UART_NUM_2;
constexpr int  DUT_TX   = 4;      // ESP IO4 -> DUT_TXD
constexpr int  DUT_RX   = 5;      // ESP IO5 <- DUT_RXD
constexpr int  DUT_BAUD = 115200;
constexpr int  DUT_WAIT_MS = 2000;   // give up on a silent target; a run takes well under 100 ms

constexpr gpio_num_t BLE_LED   = GPIO_NUM_2;     // D50 (net ESP_STAT), on while a phone is connected
constexpr gpio_num_t FPGA_DONE = GPIO_NUM_14;    // CDONE, high when the FPGA is configured
constexpr adc_channel_t VREF_ADC = ADC_CHANNEL_0;   // IO1 on ADC1 (net VREF_SENSE), target VREF / 4

// ---- BLE: one custom service, five characteristics (see docs/HardFuzz_v2_Standalone.md §5).
// 00000000-XXXX-0000-6861-72647a7a7566, least significant byte first as NimBLE wants it.
// Not a registered base: replace it for production, here and in app/lib/hardfuzz_ble.dart.
constexpr ble_uuid128_t hf_uuid(uint16_t id) {
    return {{BLE_UUID_TYPE_128},
            {0x66, 0x75, 0x7a, 0x7a, 0x64, 0x72, 0x61, 0x68, 0x00, 0x00,
             (uint8_t)(id & 0xFF), (uint8_t)(id >> 8), 0x00, 0x00, 0x00, 0x00}};
}
inline constexpr ble_uuid128_t SVC_UUID     = hf_uuid(0x0001);
inline constexpr ble_uuid128_t CHR_INFO     = hf_uuid(0x0010);
inline constexpr ble_uuid128_t CHR_CAMPAIGN = hf_uuid(0x0011);
inline constexpr ble_uuid128_t CHR_CONTROL  = hf_uuid(0x0012);
inline constexpr ble_uuid128_t CHR_STATUS   = hf_uuid(0x0013);
inline constexpr ble_uuid128_t CHR_RESULT   = hf_uuid(0x0014);

}  // namespace hf
