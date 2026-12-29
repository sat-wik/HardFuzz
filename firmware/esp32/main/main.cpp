// main.cpp — HardFuzz v2 ESP32-S3 controller.
//
// Wires the campaign engine (host/include/hardfuzz/*.hpp, the same code the PC runs) to two
// UARTs and BLE:
//   FPGA UART  --RegClient-->         the ctrl_regs interface
//   DUT  UART  --SerialDutRunner-->   the target under test
//   BLE        --BleServer-->         the phone app
// What the phone's commands do is in controller.hpp.
#include "esp_err.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"

#include "hardfuzz/dut_serial.hpp"     // SerialDutRunner

#include "ble_service.hpp"
#include "board_sense.hpp"
#include "controller.hpp"
#include "esp_uart_transport.hpp"
#include "hf_config.hpp"

namespace {

// If the target is silent although nothing powers its side of the UART, say so.
struct DutWithHint : hardfuzz::DutRunner {
    hardfuzz::DutRunner&  dut;
    const hf::BoardSense& board;
    DutWithHint(hardfuzz::DutRunner& d, const hf::BoardSense& b) : dut(d), board(b) {}
    hardfuzz::DutResult run(const hardfuzz::Fault& f) override {
        hardfuzz::DutResult r = dut.run(f);
        if (!r.valid) r.detail += "; " + hf::vref_text(board.vref_mv());
        return r;
    }
};

}  // namespace

extern "C" void app_main() {
    // The Bluetooth radio keeps its calibration in NVS.
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    static hf::EspUartTransport fpga(hf::FPGA_UART, hf::FPGA_TX, hf::FPGA_RX, hf::FPGA_BAUD);
    static hf::EspUartTransport dut (hf::DUT_UART,  hf::DUT_TX,  hf::DUT_RX,  hf::DUT_BAUD);
    static hardfuzz::SerialDutRunner dutrun(dut, hf::DUT_WAIT_MS / hf::EspUartTransport::RECV_MS);
    static hf::BoardSense board;
    static DutWithHint    dut_hint(dutrun, board);
    static hf::BleServer  ble;
    static hf::Controller ctl(fpga, dut_hint, ble);

    // Started before BLE, so the injector is disarmed before a phone can connect.
    const BaseType_t ok = xTaskCreate([](void* c) { static_cast<hf::Controller*>(c)->run(); },
                                      "campaign", 8192, &ctl, 5, nullptr);
    ESP_ERROR_CHECK(ok == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);

    ble.init(ctl, [] {
        return std::string("HardFuzz v2  fw 0.1  proto:spi,i2c,can  FPGA ") +
               (board.fpga_ready() ? "ready  " : "NOT CONFIGURED  ") + hf::vref_text(board.vref_mv());
    });
}
