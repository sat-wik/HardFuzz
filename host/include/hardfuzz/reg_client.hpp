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
    void disarm() { write(0, 0x00); }

    // Disarm first: every register write takes effect at once, so changing the protocol or
    // a parameter while reg0 is still 1 would inject with a mix of old and new settings.
    // reg4 selects the protocol on the combined tops (multi_inject_top, hardfuzz_v1_top);
    // the single-protocol tops ignore it, so writing it is always safe.
    void arm(const Fault& f) {
        const uint8_t a_lo = (uint8_t)(f.a & 0xFF), a_hi = (uint8_t)((f.a >> 8) & 0xFF);
        const uint8_t b_lo = (uint8_t)(f.b & 0xFF), b_hi = (uint8_t)((f.b >> 8) & 0xFF);
        disarm();
        switch (f.proto) {
            case Protocol::Spi:  // reg4=0, reg1/2=frame, reg3=bit
                write(4, 0); write(1, a_lo); write(2, a_hi); write(3, b_lo);
                break;
            case Protocol::I2c:  // reg4=1, reg1=byte, reg2/3=stretch
                write(4, 1); write(1, a_lo); write(2, b_lo); write(3, b_hi);
                break;
            case Protocol::Can:  // reg4=2, reg1/2=bit, reg3=width
                write(4, 2); write(1, a_lo); write(2, a_hi); write(3, b_lo);
                break;
            default:             // for example a bad byte over BLE: stay disarmed
                return;
        }
        write(0, 0x01);          // enable last
    }

    // read one of the status bytes (0x80..0x87)
    uint8_t status(uint8_t idx) { return read(0x80 + (idx & 0x7)); }
};

}  // namespace hardfuzz
