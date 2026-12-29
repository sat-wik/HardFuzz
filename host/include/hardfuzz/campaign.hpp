// hardfuzz/campaign.hpp — campaign model, DUT runner, and the campaign runner.
#pragma once
#include "fault.hpp"
#include "coverage.hpp"
#include "reg_client.hpp"
#include <algorithm>
#include <functional>
#include <string>
#include <vector>

namespace hardfuzz {

// What the DUT reported after a transaction under fault.
struct DutResult {
    bool        fault_observed = false;   // did the DUT catch/handle the injected fault?
    std::string detail;                   // free-text, e.g. "FLIP bit 3" / "I2C timeout"
    bool        valid = true;             // false: the test itself did not work (no answer, dead bus)
};

// Executes one transaction on the DUT and returns what it observed. Real impl drives
// the STM32 and parses its report; MockDut lets the whole layer run offline.
struct DutRunner {
    virtual DutResult run(const Fault& armed) = 0;
    virtual ~DutRunner() = default;
};
struct MockDut : DutRunner {
    std::function<DutResult(const Fault&)> policy;
    explicit MockDut(std::function<DutResult(const Fault&)> p) : policy(std::move(p)) {}
    DutResult run(const Fault& f) override { return policy(f); }
};

struct FaultCampaign {
    std::string        name;
    std::string        target;     // DUT under test, e.g. "STM32F446 SPI flash"
    std::string        standard;   // evidence standard, e.g. "IEC 61508"
    std::vector<Fault> faults;
};

struct ScenarioResult {
    Fault     fault;
    DutResult dut;
    bool      pass = false;
    bool      ran = true;            // false => planned only (dry run), verdict "PLANNED"
    int       coverage_at_run = 0;   // how many times this tuple had run before (0 = novel)
};

// Verdict: did the DUT behave as the scenario required?
inline bool evaluate(const Fault& f, const DutResult& r) {
    if (!r.valid) return false;                             // no evidence either way, never a pass
    if (f.expect == "tolerated") return !r.fault_observed;  // must ride through
    return r.fault_observed;                                // "detected" (default)
}

// Runs a campaign under coverage-guided scheduling: at each step it arms the
// least-covered pending fault, runs the DUT, disarms, and records the verdict.
class CampaignRunner {
    RegClient&            reg_;
    DutRunner&            dut_;
    CoverageTracker&      cov_;
    Scheduler             sched_;
    std::function<void()> after_arm_;   // live: settle time so the FPGA is armed before run
    std::function<bool(const Fault&, std::size_t)> before_;
    std::function<void(const ScenarioResult&)>     on_result_;
    bool                  confirm_ = false;

    // Run the DUT, and make sure that this fault was armed and reached the bus meanwhile.
    DutResult run_confirmed(const Fault& f) {
        uint8_t before = 0, after = 0;
        if (!reg_.confirm(f) || !reg_.injections(f.proto, before))
            return {false, "test did not run: the FPGA did not confirm the fault", false};
        DutResult r = dut_.run(f);
        if (r.valid && (!reg_.injections(f.proto, after) || after == before))
            return {false, "test did not run: no fault was injected (" + r.detail + ")", false};
        return r;
    }
public:
    CampaignRunner(RegClient& r, DutRunner& d, CoverageTracker& c)
        : reg_(r), dut_(d), cov_(c) {}

    // Hook run after arm(), before the DUT runs — used in live mode to let the arm
    // fully reach/apply on the FPGA before triggering the STM32 (they're on separate
    // serial links, so without this the run can race ahead of the arm).
    void set_after_arm(std::function<void()> f) { after_arm_ = std::move(f); }

    // Called before every scenario with its fault and the number done so far. Return false to
    // end the campaign there; the injector is disarmed at that point.
    void set_before(std::function<bool(const Fault&, std::size_t)> f) { before_ = std::move(f); }

    // Called after every scenario.
    void set_on_result(std::function<void(const ScenarioResult&)> f) { on_result_ = std::move(f); }

    // Ask the FPGA whether each fault was armed and injected. If not, the scenario counts as
    // "did not run". Without this, an FPGA that is missing, not configured or not wired to the
    // bus looks like a target that rode through the fault, and "tolerated" passes.
    void set_confirm(bool on) { confirm_ = on; }

    std::vector<ScenarioResult> run(const FaultCampaign& c) {
        std::vector<ScenarioResult> results;
        std::vector<std::size_t> pending;
        for (std::size_t i = 0; i < c.faults.size(); ++i) pending.push_back(i);

        while (!pending.empty()) {
            std::size_t bi = sched_.next(c.faults, pending, cov_);
            const Fault& f = c.faults[bi];
            if (before_ && !before_(f, results.size())) break;

            ScenarioResult sr;
            sr.fault           = f;
            sr.coverage_at_run = cov_.count(f);

            reg_.arm(f);
            if (after_arm_) after_arm_();     // let the arm settle on the FPGA (live mode)
            sr.dut = confirm_ ? run_confirmed(f) : dut_.run(f);
            reg_.disarm();
            if (sr.dut.valid) cov_.mark(f);   // a fault that was not injected covers nothing

            sr.pass = evaluate(f, sr.dut);
            results.push_back(sr);
            if (on_result_) on_result_(sr);
            pending.erase(std::remove(pending.begin(), pending.end(), bi), pending.end());
        }
        return results;
    }
};

// Small summary helper.
struct Summary { int total = 0, passed = 0, failed = 0; std::size_t unique = 0; };
inline Summary summarize(const std::vector<ScenarioResult>& rs, const CoverageTracker& cov) {
    Summary s; s.total = (int)rs.size(); s.unique = cov.unique();
    for (auto& r : rs) if (r.ran) (r.pass ? s.passed : s.failed)++;
    return s;
}

}  // namespace hardfuzz
