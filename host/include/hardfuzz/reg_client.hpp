// hardfuzz/reg_client.hpp — arm/disarm the FPGA injectors over ctrl_regs.
#pragma once
#include "transport.hpp"
#include "fault.hpp"

namespace hardfuzz {

// Talks the ctrl_regs W/R protocol; arm() writes the right registers for each
// injector top (matching host/arm.py exactly).
class RegClient {
    Transport& t_;
public:
    explicit RegClient(Transport& t) : t_(t) {}

    void    write(uint8_t addr, uint8_t data) { t_.send({0x57, addr, data}); }
    uint8_t read(uint8_t addr) {
        t_.send({0x52, addr});
        uint8_t b = 0; t_.recv(&b, 1); return b;
    }
    // The same, but tells a register that holds 0 from an FPGA that does not answer.
    bool    read(uint8_t addr, uint8_t& data) {
        t_.flush_input();
        t_.send({0x52, addr});
        return t_.recv(&data, 1) == 1;
    }
    void disarm() { write(0, 0x00); }

    // Bring the FPGA's command parser back to idle, wherever a host that was reset in the
    // middle of a command left it, and disarm. The two zeros finish any open command; in the
    // idle state they are ignored.
    void resync() { t_.send({0x00, 0x00}); disarm(); }

    // Disarm first: every register write takes effect at once, so changing the protocol or
    // a parameter while reg0 is still 1 would inject with a mix of old and new settings.
    // reg4 selects the protocol on the combined tops (multi_inject_top, hardfuzz_v1_top);
    // the single-protocol tops ignore it, so writing it is always safe.
    void arm(const Fault& f) {
        uint8_t r[5];
        disarm();
        if (!regs_for(f, r)) return;             // for example a bad byte over BLE: stay disarmed
        for (uint8_t a : {4, 1, 2, 3, 0}) write(a, r[a]);    // enable last
    }

    // Read the registers back: does the FPGA answer, and is exactly this fault armed?
    bool confirm(const Fault& f) {
        uint8_t want[5], got = 0;
        if (!regs_for(f, want)) return false;
        for (uint8_t a = 0; a < 5; ++a)
            if (!read(a, got) || got != want[a]) return false;
        return true;
    }

    // How many faults the FPGA has injected for the armed protocol, modulo 256. See the status
    // bytes in rtl/multi_inject_core.v. False if the FPGA does not answer.
    bool injections(Protocol p, uint8_t& n) {
        return read(p == Protocol::Spi ? 0x82 : p == Protocol::I2c ? 0x81 : 0x80, n);
    }

    // read one of the status bytes (0x80..0x87)
    uint8_t status(uint8_t idx) { return read(0x80 + (idx & 0x7)); }

private:
    // Registers 0 to 4 for an armed fault. False if the protocol does not exist.
    static bool regs_for(const Fault& f, uint8_t (&r)[5]) {
        const uint8_t a_lo = (uint8_t)(f.a & 0xFF), a_hi = (uint8_t)((f.a >> 8) & 0xFF);
        const uint8_t b_lo = (uint8_t)(f.b & 0xFF), b_hi = (uint8_t)((f.b >> 8) & 0xFF);
        r[0] = 0x01;
        switch (f.proto) {
            case Protocol::Spi:  // reg4=0, reg1/2=frame, reg3=bit
                r[4] = 0; r[1] = a_lo; r[2] = a_hi; r[3] = b_lo; return true;
            case Protocol::I2c:  // reg4=1, reg1=byte, reg2/3=stretch
                r[4] = 1; r[1] = a_lo; r[2] = b_lo; r[3] = b_hi; return true;
            case Protocol::Can:  // reg4=2, reg1/2=bit, reg3=width
                r[4] = 2; r[1] = a_lo; r[2] = a_hi; r[3] = b_lo; return true;
        }
        return false;
    }
};

}  // namespace hardfuzz
