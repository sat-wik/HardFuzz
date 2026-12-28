// test_targets.c — runs a whole firmware (main.c, main_i2c.c or main_multi.c, unchanged) on
// the PC. It sends the commands the host sends and reads the RESULT line, with the bus
// working, with one injected fault, and with wires off. `make test` runs it for all three.
//
//   cc -DFW='"../src/main.c"' -DHAS_SPI test/test_targets.c
//
// The register model covers UART, SPI1, I2C1, the clock and the cycle counter, as far as
// these firmwares use them. Writes are noticed at the next register access.
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static uint32_t *reg_at(uint32_t addr);
#define REG(a)  (*(volatile uint32_t *)reg_at(a))
#define REG8(a) (*(volatile uint8_t *)reg_at(a))
#define main fw_main
#include FW
#undef main

// ---- what happens on the bus ---------------------------------------------
enum { MISO_OK, MISO_HIGH, MISO_LOW, MISO_IS_MOSI };
static struct {
    int miso, flip_frame, flip_mask, flip_frame2;   // SPI
    int slave, busy, silent, slow_byte;             // I2C
    uint32_t slow_us;
    int no_hse;
} bus;

// ---- model ----------------------------------------------------------------
enum { CR = 0x40023800, PLLCFGR = 0x40023804, CFGR = 0x40023808,
       U_SR = 0x40004400, U_DR = 0x40004404, S_SR = 0x40013008, S_DR = 0x4001300C,
       I_CR1 = 0x40005400, I_DR = 0x40005410, I_SR1 = 0x40005414, I_SR2 = 0x40005418,
       CYC = 0xE0001004, PC_IDR = 0x40020810, PB_BSRR = 0x40020418 };
#define NONE 0xFFFFFF00u                            // no value written yet
static struct { uint32_t addr, val; } mem[96];
static int nmem, errors;
static uint64_t cyc;
static const char *cmd;                             // host bytes still to send
static jmp_buf done;
static char out[8192];
static int spi_n, spi_wr; static uint8_t spi_last;
static int phase, nbyte; static uint32_t sr1, sr1_seen; static uint64_t due;

static uint32_t *raw(uint32_t a) {
    for (int i = 0; i < nmem; i++) if (mem[i].addr == a) return &mem[i].val;
    if (nmem == (int)(sizeof mem / sizeof mem[0])) { puts("FAIL: register table full"); longjmp(done, 2); }
    mem[nmem].addr = a; mem[nmem].val = 0;
    return &mem[nmem++].val;
}

static void uart_flush(void) {                      // take the character written last
    uint32_t v = *raw(U_DR); size_t n = strlen(out);
    if (v != NONE && n + 1 < sizeof out) { out[n] = (char)v; out[n + 1] = 0; }
    *raw(U_DR) = NONE;
}

static uint8_t spi_answer(uint8_t tx) {             // the FPGA echoes one frame late
    uint8_t rx = spi_last; spi_last = tx;
    if (spi_n == bus.flip_frame) rx ^= (uint8_t)bus.flip_mask;
    if (spi_n == bus.flip_frame2) rx ^= 1;
    spi_n++;
    return bus.miso == MISO_HIGH ? 0xFF : bus.miso == MISO_LOW ? 0x00 : bus.miso == MISO_IS_MOSI ? tx : rx;
}

static void i2c_step(void) {
    uint32_t *cr1 = raw(I_CR1), *dr = raw(I_DR);
    if (!(*cr1 & 1)) { sr1 = 0; phase = 0; }                            // PE = 0 clears all
    if (*raw(I_SR1) != sr1_seen) { sr1 &= *raw(I_SR1) | ~(1u << 10); }  // AF: cleared by writing 0
    *raw(I_SR1) = sr1_seen = sr1;
    if (*cr1 & (1u << 9)) { *cr1 &= ~(3u << 8); phase = 0; sr1 &= ~7u; *dr = NONE; }   // STOP
    if ((*cr1 & (1u << 8)) && phase == 0) { phase = 1; due = cyc + 5 * 16; *dr = NONE; }
    if (phase == 1 && cyc >= due) { sr1 |= 1; phase = 2; nbyte = 0; *cr1 &= ~(1u << 8); }
    if (phase == 2 && *dr != NONE) { sr1 &= ~1u; phase = 3; due = cyc + 90 * 16; *dr = NONE; }
    if (phase == 3 && cyc >= due && !bus.silent) { sr1 |= bus.slave ? 2u : 1u << 10; phase = 4; }
    if (phase == 4 && *dr != NONE) {
        sr1 &= ~6u; phase = 5; *dr = NONE;
        due = cyc + (uint64_t)(90 + (nbyte++ == bus.slow_byte ? bus.slow_us : 0)) * 16;
    }
    if (phase == 5 && cyc >= due) { sr1 |= 4; phase = 4; }
    *raw(I_SR1) = sr1_seen = sr1;
    *raw(I_SR2) = bus.busy ? 2 : 0;
}

static uint32_t *reg_at(uint32_t a) {
    static uint32_t last, rx;
    int in_main_loop = last == PC_IDR;              // it looks at the button, then at the UART
    last = a;
    cyc += 4;
    uint32_t *r = raw(a);
    if (a >= I_CR1 && a <= I_SR2) i2c_step();
    switch (a) {
    case CYC:    *r = (uint32_t)cyc; break;
    case PC_IDR: *r = 1u << 13; break;                                  // button not pressed
    case U_SR:                                                          // TXE, and RXNE if a byte waits
        uart_flush();
        if (in_main_loop && !*cmd) longjmp(done, 1);                    // everything handled
        *r = 1u << 7 | (in_main_loop ? 1u << 5 : 0);
        break;
    case U_DR:                                                          // RXNE was set: this is a read
        if (!(*raw(U_SR) & 1u << 5)) break;
        *raw(U_SR) = 0; rx = (uint8_t)*cmd++;
        if (rx == 'x') bus.slave = 1;                                   // not a command: plugs the slave in
        return &rx;
    case S_SR:
        if (spi_wr == 1) { *raw(S_DR) = spi_answer((uint8_t)*raw(S_DR)); spi_wr = 2; }
        *r = 3; break;
    case S_DR:   spi_wr = spi_wr == 2 ? 0 : 1; break;
    case CR:
        *r &= ~(1u << 17 | 1u << 25);
        if (*r & 1u << 16 && !bus.no_hse) *r |= 1u << 17;
        if (*r & 1u << 24) *r |= 1u << 25;
        break;
    case PLLCFGR:
        if (*raw(CR) & 1u << 24) { puts("FAIL: PLLCFGR touched while the PLL runs"); errors++; }
        break;
    case CFGR:   *r = (*r & ~(3u << 2)) | (*r & 3u) << 2; break;
    case PB_BSRR: spi_n = spi_wr = 0; break;                            // CS moves: frame 0 again
    }
    return r;
}

// Power up, send the commands, return the last RESULT line.
static const char *session(const char *commands) {
    static char line[128];
    nmem = 0; cyc = 0; out[0] = 0; spi_n = spi_wr = phase = 0; spi_last = 0; sr1 = sr1_seen = 0;
    *raw(U_DR) = NONE; *raw(I_DR) = NONE;
    cmd = commands;
    if (!setjmp(done)) fw_main();
    char *p = NULL, *q = out;
    while ((q = strstr(q, "RESULT "))) p = q++;
    snprintf(line, sizeof line, "%.*s", p ? (int)strcspn(p, "\r\n") : 4, p ? p : "none");
    return line;
}

static void expect(const char *what, const char *commands, const char *want) {
    const char *got = session(commands);
    int ok = !strcmp(got, want);
    printf("%s: %s -> %s\n", ok ? "PASS" : "FAIL", what, got);
    if (!ok) { printf("  expected %s\n", want); errors++; }
}

static void good(void) { memset(&bus, 0, sizeof bus); bus.slave = 1; bus.flip_frame = bus.flip_frame2 = bus.slow_byte = -1; }

int main(void) {
    printf("== %s\n", FW);
#ifdef HAS_SPI
    good(); expect("SPI, no fault", "SR", "RESULT 0 SPI clean");
    int found = 0;
    for (int f = 1; f <= 8; f++) for (int b = 0; b < 8; b++) {
        good(); bus.flip_frame = f; bus.flip_mask = 1 << b;
        found += !strcmp(session("SR"), "RESULT 1 SPI flip on 1 frame(s)");
    }
    printf("%s: SPI, one injected bit: %d of 64 detected\n", found == 64 ? "PASS" : "FAIL", found);
    errors += found != 64;
    static const char *dead = "RESULT E SPI bus not working, more than one wrong bit";
    good(); bus.miso = MISO_HIGH;    expect("SPI, MISO open, reads high", "SR", dead);
    good(); bus.miso = MISO_LOW;     expect("SPI, MISO open, reads low", "SR", dead);
    good(); bus.miso = MISO_IS_MOSI; expect("SPI, MISO shorted to MOSI", "SR", dead);
    good(); bus.flip_frame = 3; bus.flip_mask = 0x18;                      expect("SPI, two wrong bits in one frame", "SR", dead);
    good(); bus.flip_frame = 3; bus.flip_mask = 0x10; bus.flip_frame2 = 6; expect("SPI, wrong bits in two frames", "SR", dead);
#endif
#ifdef HAS_I2C
    good(); expect("I2C, no fault", "IR", "RESULT 0 I2C clean");
    good(); bus.slow_byte = 3; bus.slow_us = 500;  expect("I2C, slow byte", "IR", "RESULT 1 I2C stretch fault");
    good(); bus.slow_byte = 3; bus.slow_us = 5000; expect("I2C, byte times out", "IR", "RESULT 1 I2C stretch fault");
    good(); bus.slow_byte = 3; bus.slow_us = 8;    expect("I2C, short stretch", "IR", "RESULT 0 I2C clean");
    good(); bus.slave = 0;  expect("I2C, slave not connected", "IR", "RESULT E I2C address NACK");
    good(); bus.busy = 1;   expect("I2C, bus held low", "IR", "RESULT E I2C bus stuck busy");
    good(); bus.silent = 1; expect("I2C, address never answered", "IR", "RESULT E I2C address timeout");
    good(); bus.slave = 0;  expect("I2C, slave comes back after a NACK", "IRxR", "RESULT 0 I2C clean");
#endif
#ifdef HAS_CAN
    good(); session("");
    uint32_t p = *raw(PLLCFGR), mhz = 8 * (p >> 6 & 511) / (p & 63) / (2 * (p >> 16 & 3) + 2);
    int ok = mhz == 16 && (p >> 22 & 1) && (*raw(CFGR) & 3) == 2;
    printf("%s: runs from the 8 MHz clock at %u MHz\n", ok ? "PASS" : "FAIL", (unsigned)mhz);
    errors += !ok;
    good(); bus.no_hse = 1; expect("no 8 MHz clock: SPI", "SR", "RESULT 0 SPI clean");
    good(); bus.no_hse = 1; expect("no 8 MHz clock: I2C", "IR", "RESULT 0 I2C clean");
    good(); bus.no_hse = 1; expect("no 8 MHz clock: CAN", "CR", "RESULT E CAN needs the 8 MHz clock from the ST-LINK");
#endif
    if (errors) printf("%d TEST(S) FAILED\n", errors); else printf("ALL TESTS PASSED\n");
    return errors != 0;
}
