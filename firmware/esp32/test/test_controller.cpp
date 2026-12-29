// test_controller.cpp — the ESP32 controller on a PC: the real controller.hpp and engine, with
// the worker on its own thread, against a model of the FPGA's command parser and a target that
// reacts to what is armed in that FPGA. No board, no ESP-IDF. Run: make -C firmware test-esp32
#include "../main/controller.hpp"
#include "hardfuzz/dut_serial.hpp"
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <thread>

using namespace hardfuzz;
using hf::Controller;
using hf::Reply;
using std::chrono::milliseconds;

static int errors = 0;
static void check(bool cond, const std::string& what) {
    std::printf("%s: %s\n", cond ? "PASS" : "FAIL", what.c_str());
    if (!cond) errors++;
}

// The FPGA: same states as rtl/ctrl/ctrl_regs.v.
struct Fpga : Transport {
    enum State { IDLE, W_ADDR, W_DATA, R_ADDR };
    enum Link  { UP, NO_REPLY, DEAD, BAD_REG };          // NO_REPLY: only its answers are lost
    std::mutex m;
    uint8_t r[8] = {0}, addr = 0, injected = 0;
    State state = IDLE;
    Link  link  = UP;
    std::deque<uint8_t> out;
    std::atomic<int> arms{0}, writes{0};

    void send(const uint8_t* p, std::size_t n) override {
        std::lock_guard<std::mutex> l(m);
        if (link == DEAD) return;
        for (std::size_t i = 0; i < n; ++i) switch (state) {
            case IDLE:   state = p[i] == 0x57 ? W_ADDR : p[i] == 0x52 ? R_ADDR : IDLE; break;
            case W_ADDR: addr = p[i]; state = W_DATA; break;
            case W_DATA: ++writes; if (addr < 8) { arms += addr == 0 && (p[i] & 1); r[addr] = p[i]; } state = IDLE; break;
            case R_ADDR: if (link != NO_REPLY) out.push_back(reg(p[i])); state = IDLE; break;
        }
    }
    uint8_t reg(uint8_t a) {
        if (a < 8) return r[a] ^ (link == BAD_REG && a == 3);              // BAD_REG: holds another fault
        return a == (r[4] == 0 ? 0x82 : r[4] == 1 ? 0x81 : 0x80) ? injected : 0;    // as multi_inject_core.v
    }
    std::size_t recv(uint8_t* p, std::size_t n) override {
        std::lock_guard<std::mutex> l(m);
        std::size_t k = 0;
        while (k < n && !out.empty()) { p[k++] = out.front(); out.pop_front(); }
        return k;
    }
    void flush_input() override { std::lock_guard<std::mutex> l(m); out.clear(); }
    using Transport::send;

    bool armed() { std::lock_guard<std::mutex> l(m); return r[0] & 1; }
    bool holds(int r0, int r1, int r2, int r3, int r4) {
        std::lock_guard<std::mutex> l(m);
        return r[0] == r0 && r[1] == r1 && r[2] == r2 && r[3] == r3 && r[4] == r4;
    }
};

// The target: detects whatever the FPGA injects, except an I2C stretch it is allowed to ride
// through. It sees only the FPGA's registers, never the campaign.
struct Target : Transport {
    Fpga& fpga;
    std::string out, late;
    char mode = 'S';
    std::atomic<int> runs{0};
    std::atomic<bool> silent{false}, slow{false};        // slow: answers only after we gave up
    std::atomic<bool> bus{true};                         // false: the FPGA is not wired to the target's bus
    std::function<void(int)> on_run;                     // in the middle of a run, with its number
    explicit Target(Fpga& f) : fpga(f) {}
    void send(const uint8_t* p, std::size_t n) override {
        for (std::size_t i = 0; i < n; ++i) {
            if (p[i] != 'R') { mode = (char)p[i]; continue; }
            ++runs;
            if (on_run) on_run(runs);
            std::lock_guard<std::mutex> l(fpga.m);
            const uint8_t* r = fpga.r;
            const bool on = bus && (r[0] & 1) && r[4] == (mode == 'S' ? 0 : mode == 'I' ? 1 : 2);
            const bool seen = on && !(mode == 'I' && (r[2] | r[3] << 8) < 1800);
            fpga.injected += on;
            if (silent) continue;
            (slow ? late : out) += std::string("table\r\nRESULT ") + (seen ? "1 fault seen" : "0 clean") + "\r\n";
        }
    }
    std::size_t recv(uint8_t* p, std::size_t n) override {
        std::size_t k = 0;
        while (k < n && k < out.size()) { p[k] = (uint8_t)out[k]; ++k; }
        out.erase(0, k);
        return k;
    }
    void flush_input() override { out.clear(); }
    using Transport::send;
    void deliver_late() { out += late; late.clear(); }
};

// The phone: keeps every notification.
struct Phone : Controller::Sink {
    struct Status { uint8_t state; std::size_t done, total; std::string text; };
    std::mutex m;
    std::condition_variable cv;
    std::vector<Status> status_;
    std::vector<ScenarioResult> results;
    std::function<void()> on_result, on_end;
    int finished = 0;

    void status(uint8_t s, std::size_t d, std::size_t t, const std::string& x) override {
        const bool end = s == hf::ST_DONE || s == hf::ST_STOPPED;
        if (end && on_end) on_end();
        std::lock_guard<std::mutex> l(m);
        status_.push_back({s, d, t, x});
        finished += end;
        cv.notify_all();
    }
    void result(const ScenarioResult& r) override {
        { std::lock_guard<std::mutex> l(m); results.push_back(r); cv.notify_all(); }
        if (on_result) on_result();
    }
    template <class F> bool wait(F f) {
        std::unique_lock<std::mutex> l(m);
        return cv.wait_for(l, std::chrono::seconds(20), f);
    }
    bool wait_done(int n = 1) { return wait([&] { return finished >= n; }); }
    std::size_t count() { std::lock_guard<std::mutex> l(m); return results.size(); }
    int ended() { std::lock_guard<std::mutex> l(m); return finished; }
    int passed() { std::lock_guard<std::mutex> l(m); int n = 0; for (auto& r : results) n += r.pass; return n; }
    Status last() { std::lock_guard<std::mutex> l(m); return status_.back(); }
};

template <class F> static bool eventually(F f) {
    for (int i = 0; i < 2000; ++i) { if (f()) return true; std::this_thread::sleep_for(milliseconds(5)); }
    return false;
}

struct Bench {
    Fpga fpga; Target target{fpga}; Phone phone;
    SerialDutRunner dut{target, 5};
    Controller ctl{fpga, dut, phone};
    std::thread worker;
    void boot() { worker = std::thread([this] { ctl.run(); }); }
    explicit Bench(bool start = true) { if (start) boot(); }
    ~Bench() { ctl.quit(); if (worker.joinable()) worker.join(); }

    Reply control(std::vector<uint8_t> b) { return ctl.write_control(b.data(), b.size()); }
    Reply start() { return control({hf::CTL_START}); }
    Reply stop()  { return control({hf::CTL_STOP}); }
    Reply chunks(const std::string& s) {                 // as app/lib/hardfuzz_ble.dart does
        for (std::size_t i = 0; i < s.size(); i += 180) {
            const std::string c = s.substr(i, 180);
            Reply r = ctl.write_campaign((const uint8_t*)c.data(), c.size());
            if (r != Reply::Ok) return r;
        }
        return Reply::Ok;
    }
    Reply push(const std::string& s) {
        Reply r = chunks(s);
        const uint8_t end = 0;
        return r == Reply::Ok ? ctl.write_campaign(&end, 1) : r;
    }
};

static std::string file(const char* name) {
    std::ifstream f(std::string(CAMPAIGNS) + "/" + name);
    std::stringstream s; s << f.rdbuf(); return s.str();
}

int main() {
    const std::string multi = file("multi.json"), sweep = file("spi_sweep.json");
    check(!multi.empty() && !sweep.empty(), "campaign files found");

    // ---- bytes on the air, as app/lib/models.dart decodes them ----
    {
        check(hf::ST_IDLE == 0 && hf::ST_RUNNING == 1 && hf::ST_DONE == 2 && hf::ST_STOPPED == 3, "Status states");
        check(hf::encode_status(1, 258, 772, "ab") == hf::Bytes({1, 2, 1, 4, 3, 'a', 'b'}), "Status layout");
        check(hf::encode_status(2, 0, 0, std::string(99, 'x')).size() == 5 + 32, "Status id is cut at 32 bytes");
        check(hf::att_error(Reply::Ok) == 0 && hf::att_error(Reply::Busy) == 0x99 && hf::att_error(Reply::BadCommand) == 0x9D, "refusal codes");
        check(hf::vref_text(3289) == "VREF 3.2 V" && hf::vref_text(5012) == "VREF 5.0 V" && hf::vref_text(-1) == "VREF not measured" &&
              hf::vref_text(64) == "VREF 0.0 V (too low, does the target supply it?)", "Device Info names the target's supply");
        ScenarioResult r; r.fault.id = "S1"; r.dut = {true, "ok"}; r.pass = false;
        check(hf::encode_result(r) == hf::Bytes({1, 0, 'S', '1', 0, 'o', 'k'}), "Result layout");
        r.dut.detail = std::string(500, 'd');
        check(hf::encode_result(r).size() == 160, "Result is cut at 160 bytes");
    }

    // ---- a whole campaign ----
    {
        Bench b;
        check(b.push(multi) == Reply::Ok && b.start() == Reply::Ok, "multi.json is accepted and starts");
        check(b.phone.wait_done() && b.phone.count() == 7 && b.phone.passed() == 7, "multi.json: 7 of 7 pass");
        check(!b.fpga.armed(), "the injector is disarmed when the phone hears the campaign is done");
        std::vector<Phone::Status>& s = b.phone.status_;
        bool order = s.size() == 8;
        for (std::size_t i = 0; order && i < 7; ++i)
            order = s[i].state == hf::ST_RUNNING && s[i].done == i && s[i].total == 7 && s[i].text == b.phone.results[i].fault.id;
        check(order && s[7].state == hf::ST_DONE && s[7].done == 7 && s[7].total == 7, "Status names the running scenario, 0/7 to 6/7, then done 7/7");
        check(b.start() == Reply::Ok && b.phone.wait_done(2) && b.phone.count() == 14, "the same campaign can run again");
    }
    {
        Bench b(false);
        bool armed = true, once = false; Reply r = Reply::Busy;
        b.phone.on_end = [&] { if (!once) { once = true; armed = b.fpga.armed(); r = b.start(); } };
        b.boot(); b.push(multi); b.start();
        check(b.phone.wait_done(2) && !armed, "already disarmed at the moment the phone hears it is done");
        check(r == Reply::Ok && b.phone.count() == 14, "and a START at that moment is accepted");
    }

    // ---- same order and verdicts as the PC ----
    for (const char* name : {"can.json", "can_sweep.json", "example.json", "i2c.json", "i2c_sweep.json", "multi.json", "spi_sweep.json"}) {
        Fpga f; Target t(f); SerialDutRunner d(t, 5); RegClient rc(f); CoverageTracker cov;
        const auto pc = CampaignRunner(rc, d, cov).run(campaign_from_json(file(name)));
        Bench b;
        bool same = b.push(file(name)) == Reply::Ok && b.start() == Reply::Ok && b.phone.wait_done()
                    && b.phone.results.size() == pc.size();
        for (std::size_t i = 0; same && i < pc.size(); ++i) {
            const ScenarioResult &x = pc[i], &y = b.phone.results[i];
            same = x.fault.id == y.fault.id && x.pass == y.pass && x.dut.detail == y.dut.detail;
        }
        check(same && !pc.empty(), std::string(name) + ": same order and verdicts as the PC (" + std::to_string(pc.size()) + ")");
    }

    // ---- requests in the middle of a scenario ----
    {
        Bench b(false);
        Reply again = Reply::Ok;
        b.target.on_run = [&](int n) { if (n == 3) { b.stop(); again = b.start(); } };
        b.boot(); b.push(sweep); b.start();
        check(b.phone.wait_done() && b.phone.count() == 3, "STOP ends the campaign after the scenario that is running");
        check(again == Reply::Busy, "START before that is refused, so nothing runs twice");
        check(b.phone.last().state == hf::ST_STOPPED && b.phone.last().done == 3 && b.phone.last().total == 67, "the phone hears that it was stopped after 3 of 67");
        check(!b.fpga.armed(), "STOP leaves the injector disarmed");
        check(b.start() == Reply::Ok && b.phone.wait_done(2) && b.phone.last().done == 67, "START after STOP runs it all");
    }
    {
        Bench b(false);
        Reply r[3] = {Reply::Ok, Reply::Ok, Reply::Ok};
        b.target.on_run = [&](int n) { if (n == 2) { r[0] = b.push(multi); r[1] = b.start(); r[2] = b.control({hf::CTL_ARM, 0, 5, 0, 3, 0}); } };
        b.boot(); b.push(sweep); b.start();
        check(b.phone.wait_done() && r[0] == Reply::Busy && r[1] == Reply::Busy && r[2] == Reply::Busy,
              "a new campaign, START and manual ARM are refused while one runs");
        check(b.phone.count() == 67 && b.phone.passed() == 67, "and do not disturb it");
    }

    // ---- campaigns that cannot run ----
    {
        Bench b;
        check(b.start() == Reply::NoCampaign, "START without a campaign is refused");
        for (const char* bad : {"", "{", "nonsense", "[]", "{}", "{\"faults\":[]}", "{\"faults\":[{\"id\":\"x\"}", "tru", "nul", "-",
                                "{\"faults\":[{\"id\":\"x\",\"protocol\":\"uart\",\"a\":1,\"b\":1}]}",
                                "{\"faults\":[{\"id\":\"x\",\"protocol\":\"spi\",\"frame\":1,\"bit\":8}]}"}) {
            b.push(multi);
            const Reply r = b.push(bad);
            check(r == Reply::BadCampaign && b.start() == Reply::NoCampaign, std::string("refused, and the old one does not run: ") + bad);
        }
        b.chunks(multi);                                 // its last write, the 0x00, never arrived
        check(b.push(sweep) == Reply::BadCampaign && b.push(sweep) == Reply::Ok, "two campaigns run together are refused, then a retry works");
        const std::string deep = "{\"faults\":[" + std::string(20000, '[');
        check(b.push(deep) == Reply::BadCampaign, "20000 nested brackets are refused, not a stack overflow");
        check(b.push(std::string(Controller::MAX_CAMPAIGN + 1, ' ')) == Reply::TooBig, "a campaign that is too long is refused");
        check(b.push(multi) == Reply::Ok, "and the next good one is accepted");
        check(b.control({}) == Reply::BadCommand && b.control({0x77}) == Reply::BadCommand &&
              b.control({hf::CTL_ARM, 0, 5, 0, 3}) == Reply::BadCommand && b.control({hf::CTL_ARM, 3, 5, 0, 3, 0}) == Reply::BadCommand &&
              b.control({hf::CTL_ARM, 0, 5, 0, 8, 0}) == Reply::BadCommand,
              "unknown, short and impossible commands are refused");
        b.stop();
        check(eventually([&] { return b.fpga.writes > 1; }) && b.fpga.arms == 0, "nothing above armed the injector");
    }

    // ---- the phone goes away ----
    {
        Bench b(false);
        b.target.on_run = [&](int n) { if (n == 2) b.ctl.disconnected(); };
        b.boot(); b.chunks(multi.substr(0, 400)); b.ctl.disconnected();
        check(b.push(sweep) == Reply::Ok, "half a campaign from before a disconnect is dropped");
        b.start();
        check(b.phone.wait_done() && b.phone.count() == 2 && !b.fpga.armed(), "a disconnect ends the campaign and disarms");
    }

    // ---- manual ARM ----
    {
        Bench b;
        check(b.control({hf::CTL_ARM, 0, 5, 0, 3, 0}) == Reply::Ok && eventually([&] { return b.fpga.holds(1, 5, 0, 3, 0); }),
              "the bring-up guide's manual arm (SPI, frame 5, bit 3)");
        check(b.phone.wait([&] { return !b.phone.status_.empty(); }) && b.phone.last().text == "armed", "the phone hears it is armed");
        b.stop();
        check(eventually([&] { return !b.fpga.armed(); }), "STOP disarms a manual arm");
        b.control({hf::CTL_ARM, 1, 2, 0, 0x60, 0xEA});
        check(eventually([&] { return b.fpga.holds(1, 2, 0x60, 0xEA, 1); }), "manual arm, I2C with a 60000 stretch");
        b.ctl.disconnected();
        check(eventually([&] { return !b.fpga.armed(); }), "a disconnect disarms a manual arm");
        b.control({hf::CTL_ARM, 2, 0x2C, 1, 6, 0});
        check(eventually([&] { return b.fpga.holds(1, 0x2C, 1, 6, 2); }), "manual arm, CAN bit 300 width 6");
        b.push(multi); b.start();
        check(b.phone.wait_done() && b.phone.passed() == 7 && !b.fpga.armed(), "a campaign after a manual arm still passes and disarms");
    }

    // ---- an FPGA that is not there must not look like a target that rode through ----
    for (Fpga::Link link : {Fpga::DEAD, Fpga::NO_REPLY, Fpga::BAD_REG}) {
        const std::string name = link == Fpga::DEAD ? "FPGA dead: " : link == Fpga::NO_REPLY ? "FPGA cannot answer: " : "FPGA holds another fault: ";
        Bench b(false); b.fpga.link = link; b.boot();
        b.push(multi); b.start();
        check(b.phone.wait_done() && b.phone.count() == 7 && b.phone.passed() == 0, name + "all 7 fail, the tolerated one too");
        check(b.target.runs == 0 && b.phone.results[0].dut.detail == "test did not run: the FPGA did not confirm the fault", name + "and the reason is given");
        check(!b.fpga.armed(), name + "nothing stays armed");
        b.control({hf::CTL_ARM, 0, 5, 0, 3, 0});
        check(b.phone.wait([&] { return b.phone.status_.back().state == hf::ST_IDLE; }) && b.phone.last().text == "FPGA does not answer" && !b.fpga.armed(),
              name + "a manual arm says so and is taken back");
    }

    {
        Bench b(false); b.target.bus = false; b.boot();
        b.push(multi); b.start();
        check(b.phone.wait_done() && b.phone.count() == 7 && b.phone.passed() == 0 && b.target.runs == 7, "FPGA not on the target's bus: all 7 fail, the tolerated one too");
        check(b.phone.results[0].dut.detail == "test did not run: no fault was injected (clean)", "and the reason is given");
    }

    // ---- a target that is silent, or answers too late ----
    {
        Bench b(false); b.target.silent = true; b.boot();
        b.push(multi); b.start();
        check(b.phone.wait_done() && b.phone.count() == 7 && b.phone.passed() == 0, "silent target: all 7 fail");
    }
    {
        Bench b(false); b.target.slow = true;            // the first run answers late, the others never
        b.phone.on_result = [&] { b.target.deliver_late(); b.target.slow = false; b.target.silent = true; };
        b.boot(); b.push(multi); b.start();
        check(b.phone.wait_done() && b.phone.passed() == 0, "a late answer does not count for the next fault");
    }

    // ---- the ESP32 restarts while the FPGA is armed, at any point of a command ----
    for (std::vector<uint8_t> cut : {std::vector<uint8_t>{}, {0x57}, {0x57, 0x03}, {0x57, 0x00}, {0x52}}) {
        Bench b(false);
        RegClient(b.fpga).arm(Fault{"x", Protocol::Spi, 5, 3, "detected", ""});
        if (!cut.empty()) b.fpga.send(cut.data(), cut.size());
        const bool was = b.fpga.armed();
        b.boot();
        check(was && eventually([&] { return !b.fpga.armed(); }) && b.push(multi) == Reply::Ok && b.start() == Reply::Ok &&
              b.phone.wait_done() && b.phone.passed() == 7, "boot disarms the FPGA, " + std::to_string(cut.size()) + " bytes into a command");
    }

    // ---- 3000 random requests while campaigns run ----
    {
        Bench b;
        std::srand(1);
        int ok = 0;
        for (int i = 0; i < 3000; ++i) {
            switch (std::rand() % 8) {
            case 0: case 1: b.push(multi); break;
            case 2: case 3: ok += b.start() == Reply::Ok; break;
            case 4: b.stop(); break;
            case 5: b.control({hf::CTL_ARM, (uint8_t)(std::rand() % 4), 5, 0, 3, 0}); break;
            case 6: b.ctl.disconnected(); break;
            case 7: std::this_thread::sleep_for(std::chrono::microseconds(std::rand() % 300)); break;
            }
        }
        b.ctl.disconnected();
        check(ok > 50 && b.phone.wait_done(ok) && eventually([&] { return !b.fpga.armed(); }),
              "3000 random requests: every START ends, and the injector ends disarmed");
        std::this_thread::sleep_for(milliseconds(50));
        check(b.phone.ended() == ok && !b.fpga.armed(), "and stays that way (" + std::to_string(ok) + " campaigns)");
    }

    std::printf(errors ? "\n%d TEST(S) FAILED\n" : "\nALL TESTS PASSED\n", errors);
    return errors ? 1 : 0;
}
