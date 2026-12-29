// ble_protocol.hpp — the bytes that go over BLE. The app's side is app/lib/hardfuzz_ble.dart
// (commands) and app/lib/models.dart (Status and Result), and the two must match.
#pragma once
#include <cstdint>
#include <string>
#include <vector>
#include "hardfuzz/campaign.hpp"

namespace hf {

// Control: the first byte is the command.
enum : uint8_t {
    CTL_START = 0x01,
    CTL_STOP  = 0x02,
    CTL_ARM   = 0x10,      // then proto (0 SPI, 1 I2C, 2 CAN), a u16le, b u16le
};

// Status: the first byte is the state. STOPPED is a campaign that ended early, after STOP or for
// lack of memory; the app shows it as done, so compare done with total.
enum : uint8_t { ST_IDLE = 0, ST_RUNNING = 1, ST_DONE = 2, ST_STOPPED = 3 };

// Answer to a write on Campaign or Control. The phone sees a refusal as an ATT error.
enum class Reply : uint8_t {
    Ok          = 0,
    Busy        = 1,       // a campaign is running
    NoCampaign  = 2,       // START without a campaign
    BadCampaign = 3,       // not JSON, no faults, or a fault that cannot be injected
    TooBig      = 4,       // campaign longer than Controller::MAX_CAMPAIGN
    BadCommand  = 5,       // unknown command, too short, or a fault that cannot be injected
};

// 0x99 to 0x9D. The specification leaves 0x80 to 0x9F to the application, but Android reports
// errors of its own Bluetooth stack in the lower half of that range.
inline int att_error(Reply r) { return r == Reply::Ok ? 0 : 0x98 + static_cast<int>(r); }

// Device Info ends with the state of the board. mv < 0: not measured.
inline std::string vref_text(int mv) {
    if (mv < 0) return "VREF not measured";
    const std::string volts = std::to_string(mv / 1000) + "." + std::to_string(mv % 1000 / 100) + " V";
    return "VREF " + volts + (mv < 3000 ? " (too low, does the target supply it?)" : "");
}

using Bytes = std::vector<uint8_t>;

// [state][done u16le][total u16le][text], text = id of the scenario that is running
inline Bytes encode_status(uint8_t state, std::size_t done, std::size_t total, const std::string& text) {
    Bytes p{state, (uint8_t)(done & 0xFF), (uint8_t)(done >> 8), (uint8_t)(total & 0xFF), (uint8_t)(total >> 8)};
    p.insert(p.end(), text.begin(), text.begin() + (text.size() < 32 ? text.size() : 32));
    return p;
}

// [observed][pass]["id\0detail"]
inline Bytes encode_result(const hardfuzz::ScenarioResult& r) {
    constexpr std::size_t MAX = 160;
    Bytes p{(uint8_t)r.dut.fault_observed, (uint8_t)r.pass};
    p.insert(p.end(), r.fault.id.begin(), r.fault.id.end());
    p.push_back(0);
    p.insert(p.end(), r.dut.detail.begin(), r.dut.detail.end());
    if (p.size() > MAX) p.resize(MAX);
    return p;
}

}  // namespace hf
