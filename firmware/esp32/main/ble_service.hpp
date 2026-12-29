// ble_service.hpp — the HardFuzz GATT service (see docs/HardFuzz_v2_Standalone.md §5).
// Passes the phone's writes to the Controller and the Controller's progress to the phone.
#pragma once
#include <functional>
#include <string>
#include "controller.hpp"

namespace hf {

class BleServer : public Controller::Sink {
public:
    // Bring up NimBLE, register the service, start advertising as "HardFuzz". Call once,
    // after nvs_flash_init(). `info` makes the text of Device Info, at every read.
    void init(Controller& ctl, std::function<std::string()> info);

    // Notifications to the phone; dropped while none is connected.
    void status(uint8_t state, std::size_t done, std::size_t total, const std::string& text) override;
    void result(const hardfuzz::ScenarioResult& r) override;
};

}  // namespace hf
