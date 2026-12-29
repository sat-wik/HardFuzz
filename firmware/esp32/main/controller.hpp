// controller.hpp — what the phone's commands do. No ESP-IDF in here, so firmware/esp32/test/
// runs all of it on a PC.
//
// Two tasks share a Controller:
//   BLE task      write_campaign(), write_control(), disconnected(). They only check the
//                 request and pass it on. They never touch a UART and never wait for a test.
//   worker task   run(). The only one that talks to the FPGA and to the target.
//
// The injector is armed only while a scenario runs, or after a manual ARM until STOP, START or
// the phone disconnecting.
#pragma once
#include <atomic>
#include <condition_variable>
#include <exception>
#include <mutex>
#include <string>
#include "hardfuzz/campaign.hpp"
#include "hardfuzz/json.hpp"
#include "hardfuzz/reg_client.hpp"
#include "ble_protocol.hpp"

namespace hf {

class Controller {
public:
    // Where progress goes. Called from the worker task.
    struct Sink {
        virtual void status(uint8_t state, std::size_t done, std::size_t total, const std::string& text) = 0;
        virtual void result(const hardfuzz::ScenarioResult& r) = 0;
        virtual ~Sink() = default;
    };

    static constexpr std::size_t MAX_CAMPAIGN = 32 * 1024;   // the largest in host/campaigns/ is 24 KB

    Controller(hardfuzz::Transport& fpga, hardfuzz::DutRunner& dut, Sink& sink)
        : reg_(fpga), dut_(dut), sink_(sink) {}

    // ---- BLE task ----

    // Campaign characteristic: JSON in pieces, then a single 0x00.
    Reply write_campaign(const uint8_t* p, std::size_t n) {
        std::lock_guard<std::mutex> lock(m_);
        if (busy_) { text_.clear(); return Reply::Busy; }
        campaign_ = {};                       // never START an old campaign after a failed push
        try {
            if (n == 1 && p[0] == 0) {
                std::string text;
                text.swap(text_);
                campaign_ = hardfuzz::campaign_from_json(text);
                return campaign_.faults.empty() ? Reply::BadCampaign : Reply::Ok;
            }
            if (text_.size() + n <= MAX_CAMPAIGN) {
                text_.append(reinterpret_cast<const char*>(p), n);
                return Reply::Ok;
            }
        } catch (const std::bad_alloc&) {     // falls through to TooBig
        } catch (const std::exception&) {
            return Reply::BadCampaign;
        }
        std::string().swap(text_);
        return Reply::TooBig;
    }

    // Control characteristic.
    Reply write_control(const uint8_t* p, std::size_t n) {
        std::lock_guard<std::mutex> lock(m_);
        switch (n ? p[0] : 0) {
        case CTL_START:
            if (busy_) return Reply::Busy;
            if (campaign_.faults.empty()) return Reply::NoCampaign;
            busy_ = true;
            stop_ = false;
            post(Cmd::Run);
            return Reply::Ok;
        case CTL_STOP:
            stop();
            return Reply::Ok;
        case CTL_ARM: {
            if (busy_) return Reply::Busy;
            if (n < 6) return Reply::BadCommand;
            hardfuzz::Fault f;
            f.proto = static_cast<hardfuzz::Protocol>(p[1]);
            f.a     = p[2] | (p[3] << 8);
            f.b     = p[4] | (p[5] << 8);
            if (!hardfuzz::fault_fits(f)) return Reply::BadCommand;
            manual_ = f;
            post(Cmd::Arm);
            return Reply::Ok;
        }
        default:
            return Reply::BadCommand;
        }
    }

    // Nobody is left to see results or to press STOP: end the campaign and disarm.
    void disconnected() {
        std::lock_guard<std::mutex> lock(m_);
        text_.clear();
        stop();
    }

    // ---- worker task ----

    void run() {
        reg_.resync();                        // the FPGA may still be armed from before a reset
        for (;;) {
            Cmd cmd;
            hardfuzz::Fault fault;
            {
                std::unique_lock<std::mutex> lock(m_);
                cv_.wait(lock, [this] { return cmd_ != Cmd::None; });
                cmd   = cmd_;
                cmd_  = Cmd::None;
                fault = manual_;
            }
            switch (cmd) {
            case Cmd::Run:    run_campaign(); break;
            case Cmd::Disarm: reg_.disarm();  break;
            case Cmd::Arm:
                reg_.arm(fault);
                if (reg_.confirm(fault)) {
                    sink_.status(ST_IDLE, 0, 0, "armed");
                } else {
                    reg_.disarm();
                    sink_.status(ST_IDLE, 0, 0, "FPGA does not answer");
                }
                break;
            case Cmd::Quit:   return;
            case Cmd::None:   break;
            }
        }
    }

    void quit() {                             // for the tests: lets run() return
        std::lock_guard<std::mutex> lock(m_);
        stop_ = true;
        post(Cmd::Quit);
    }

private:
    enum class Cmd { None, Run, Arm, Disarm, Quit };

    void post(Cmd c) { cmd_ = c; cv_.notify_one(); }          // with m_ held
    void stop() { stop_ = true; if (!busy_) post(Cmd::Disarm); }   // with m_ held

    void run_campaign() {
        const std::size_t total = campaign_.faults.size();    // campaign_ is ours while busy_
        std::size_t done = 0;
        try {
            hardfuzz::CoverageTracker cov;
            hardfuzz::CampaignRunner runner(reg_, dut_, cov);
            runner.set_confirm(true);
            runner.set_before([&](const hardfuzz::Fault& f, std::size_t n) {
                if (stop_) return false;
                sink_.status(ST_RUNNING, n, total, f.id);
                return true;
            });
            runner.set_on_result([&](const hardfuzz::ScenarioResult& r) {
                ++done;
                sink_.result(r);
            });
            runner.run(campaign_);
        } catch (const std::exception&) {     // out of memory: ends as STOPPED
        }
        reg_.disarm();
        {
            std::lock_guard<std::mutex> lock(m_);
            busy_ = false;
        }
        sink_.status(done == total ? ST_DONE : ST_STOPPED, done, total, "");
    }

    hardfuzz::RegClient  reg_;                // worker task only
    hardfuzz::DutRunner& dut_;                // worker task only
    Sink&                sink_;

    std::mutex              m_;               // guards everything below
    std::condition_variable cv_;
    Cmd                     cmd_  = Cmd::None;
    bool                    busy_ = false;    // from START until the injector is disarmed again
    std::string             text_;            // campaign received so far
    hardfuzz::FaultCampaign campaign_;
    hardfuzz::Fault         manual_;
    std::atomic<bool>       stop_{false};     // also read without m_ between scenarios
};

}  // namespace hf
