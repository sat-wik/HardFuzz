// test_can.c — runs the driver in src/can.h on the PC against a model of the STM32's CAN
// registers. The model enforces the access rules of the reference manual (RM0390) and
// plays the outcome of one frame per scenario. `make test` in firmware/ builds and runs it.
#include <stdint.h>
#include <stdio.h>
#include <string.h>

// ---- what main_multi.c normally provides ---------------------------------
static uint32_t *reg_at(uint32_t addr);
static uint32_t cycles(void);
#define REG(a) (*reg_at(a))
#define CLK_MHZ 16u
#define DWT_CYCCNT cycles()
#define RCC_APB1ENR REG(0x40023840)
#define GPIOA 0x40020000u
#define GPIOB 0x40020400u
#define MODER(p) REG((p)+0x00)
#define PUPDR(p) REG((p)+0x0C)
#define BSRR(p)  REG((p)+0x18)
#define AFRH(p)  REG((p)+0x24)
static char out[4096];
static void uputs(const char *s) { strncat(out, s, sizeof out - strlen(out) - 1); }
static void udec(uint32_t v) { char b[12]; snprintf(b, sizeof b, "%u", (unsigned)v); uputs(b); }
static void emit(char code, const char *d) { char b[2] = {code, 0}; uputs("RESULT "); uputs(b); uputs(" "); uputs(d); uputs("\r\n"); }
#include "../src/can.h"

// ---- register model ------------------------------------------------------
enum { APB1ENR = 0x40023840, APB1RSTR = 0x40023820 };
typedef struct {
    const char *name;
    int stuck;            // bus never recessive: INAK stays set
    int never_done;
    uint32_t tsr;         // TXOK / ALST / TERR of CAN1 next to RQCP
    int tx_lec, rx_lec;   // first error codes
    int tx_lec2, rx_lec2; // codes that follow 20 us later and must not replace the first
    int got; uint32_t rir, rdlr;
    const char *want;
} scenario_t;

static struct { uint32_t addr, val, seen; } mem[128];
static int nmem, errors, violations, resets, sends;
static uint64_t now_cyc;
static uint64_t sent_at;                    // 0 = nothing on the bus
static const scenario_t *sc;
static uint32_t odr[2];

static uint32_t *raw(uint32_t a) {
    for (int i = 0; i < nmem; i++) if (mem[i].addr == a) return &mem[i].val;
    mem[nmem].addr = a; mem[nmem].val = 0; mem[nmem].seen = 0;
    return &mem[nmem++].val;
}
static void set(uint32_t a, uint32_t v) { *raw(a) = v; for (int i = 0; i < nmem; i++) if (mem[i].addr == a) mem[i].seen = v; }
static void violation(const char *what) { printf("  rule broken: %s\n", what); violations++; }
static uint32_t field(uint32_t v, int lo, int bits) { return v >> lo & ((1u << bits) - 1); }

static void reset_can(uint32_t c) {
    // the TX pins must be plain outputs driven high while the controller is in reset
    if (field(*raw(c == CAN1 ? GPIOA : GPIOB), c == CAN1 ? 24 : 26, 2) != 1 || !(odr[c != CAN1] >> (c == CAN1 ? 12 : 13) & 1))
        violation("controller reset while its TX pin is connected or low");
    set(c + 0x00, 0x00010002); set(c + 0x04, 0x00000C02); set(c + 0x08, 0x1C000000);
    set(c + 0x0C, 0); set(c + 0x18, 0); set(c + 0x1C, 0x01230000); set(c + 0x180, 0);
    if (c == CAN1) { set(CAN1 + 0x200, 0x2A1C0E01); set(CAN1 + 0x21C, 0); }
    resets++; sent_at = 0;
}
static void written(uint32_t a, uint32_t old, uint32_t v) {
    if (a == APB1RSTR) {
        if (v >> 25 & 1) reset_can(CAN1);
        if (v >> 26 & 1) reset_can(CAN2);
        return;
    }
    if (a == GPIOA + 0x18 || a == GPIOB + 0x18) { int p = a == GPIOB + 0x18; odr[p] |= v & 0xFFFF; odr[p] &= ~(v >> 16); return; }
    if (a < CAN1 || a >= CAN2 + 0x400) return;
    uint32_t c = a < CAN2 ? CAN1 : CAN2, r = a - c;
    if ((*raw(APB1ENR) & CAN_CLOCKS) != CAN_CLOCKS) violation("CAN register used without its clock");
    if (*raw(APB1RSTR) & CAN_CLOCKS) violation("CAN register written while in reset");
    if (r == 0x1C && !(*raw(c + 0x04) & 1)) violation("BTR written outside initialization mode");
    if (r > 0x200 && r != 0x21C && !(*raw(CAN1 + 0x200) & 1) && *raw(CAN1 + 0x21C)) violation("filter changed while active");
    if (r == 0x200 && (v & ~0x3F01u) != (0x2A1C0E01u & ~0x3F01u)) violation("reserved bits of FMR changed");
    if (r >= 0x200 && c == CAN2) violation("filter registers exist only in CAN1");
    if (r == 0x18) { set(a, (old & ~0x70u) | (v & 0x70u)); return; }   // only LEC is writable
    if (r == 0x180 && (v & 1)) {
        sends++;
        if ((*raw(CAN1 + 4) & 3) || (*raw(CAN2 + 4) & 3)) violation("send before both controllers are on the bus");
        if (field(*raw(GPIOA), 24, 2) != 2 || field(*raw(GPIOB), 26, 2) != 2 || field(*raw(GPIOA), 22, 2) != 2 || field(*raw(GPIOB), 24, 2) != 2)
            violation("send while a CAN pin is not connected");
        if (!(*raw(CAN1) >> 4 & 1)) violation("send with automatic retry on");
        if (v != ((0x555u << 21) | 1) || (*raw(CAN1 + 0x184) & 0xF) != 4 || *raw(CAN1 + 0x188) != 0xF00F5AA5u) violation("wrong frame in the mailbox");
        if ((*raw(CAN1 + 0x200) & 1) || *raw(CAN1 + 0x21C) != 1u << 14 || field(*raw(CAN1 + 0x200), 8, 6) != 14 ||
            !(*raw(CAN1 + 0x20C) >> 14 & 1) || (*raw(CAN1 + 0x204) >> 14 & 1) || (*raw(CAN1 + 0x214) >> 14 & 1) || *raw(CAN1 + 0x2B4))
            violation("CAN2 does not accept every frame into FIFO 0");
        sent_at = now_cyc;
    }
}
static void lec(uint32_t c, int code) { if (code) set(c + 0x18, (*raw(c + 0x18) & ~0x70u) | (uint32_t)code << 4 | (c == CAN1 ? 8u << 16 : 1u << 24)); }

// Every access takes 0.5 us here. First look for a write done since the last access, then
// let the hardware move on.
static void step(void) {
    for (int i = 0; i < nmem; i++) if (mem[i].val != mem[i].seen) { uint32_t old = mem[i].seen; mem[i].seen = mem[i].val; written(mem[i].addr, old, mem[i].val); }
    now_cyc += 8;
    for (int k = 0; k < 2; k++) {
        uint32_t c = k ? CAN2 : CAN1, mcr = *raw(c), msr = *raw(c + 4);
        if (mcr & 2) continue;                                     // still asleep
        msr &= ~2u;
        if (mcr & 1) msr |= 1; else if (!sc->stuck) msr &= ~1u;
        set(c + 4, msr);
    }
    if (!sent_at) return;
    uint64_t us = (now_cyc - sent_at) / 16;
    if (us >= 60 && us < 62) { lec(CAN1, sc->tx_lec); lec(CAN2, sc->rx_lec); }
    if (us >= 80 && us < 82) { lec(CAN1, sc->tx_lec2); lec(CAN2, sc->rx_lec2); }
    if (us >= 164 && !sc->never_done) {
        if (sc->got) { set(CAN2 + 0x0C, 1); set(CAN2 + 0x1B0, sc->rir); set(CAN2 + 0x1B4, 4); set(CAN2 + 0x1B8, sc->rdlr); }
        if ((sc->tsr & 2) && !sc->tx_lec) set(CAN1 + 0x18, *raw(CAN1 + 0x18) & ~0x70u);
        if (sc->got && !sc->rx_lec) set(CAN2 + 0x18, *raw(CAN2 + 0x18) & ~0x70u);
        set(CAN1 + 0x08, 0x1C000001 | sc->tsr); sent_at = 0;
    }
}
static uint32_t *reg_at(uint32_t a) { step(); return raw(a); }
static uint32_t cycles(void) { step(); return (uint32_t)now_cyc; }

static void check(int ok, const char *what) { printf("%s: %s\n", ok ? "PASS" : "FAIL", what); errors += !ok; }

#define OK_ID (0x555u << 21)
#define GOOD 0xF00F5AA5u
#define TXOK 2u
#define ALST 4u
#define TERR 8u
static const scenario_t scenarios[] = {
    {"clean frame",                          0,0, TXOK, 0,0, 0,0, 1, OK_ID, GOOD, "RESULT 0 CAN clean"},
    {"data bit forced dominant",             0,0, TERR, 4,1, 2,2, 0, 0, 0, "RESULT 1 CAN bit error, frame not delivered"},
    {"ID bit forced dominant",               0,0, ALST, 0,1, 1,0, 0, 0, 0, "RESULT 1 CAN arbitration lost, frame not delivered"},
    {"delimiter forced dominant",            0,0, TERR, 2,2, 0,0, 0, 0, 0, "RESULT 1 CAN form error, frame not delivered"},
    {"receiver sees a CRC error, no ACK",    0,0, TERR, 3,6, 0,0, 0, 0, 0, "RESULT 1 CAN receiver rejected the frame"},
    {"error after the receiver accepted",    0,0, TERR, 4,0, 0,0, 1, OK_ID, GOOD, "RESULT 1 CAN sender error after the frame was received"},
    {"wrong data accepted",                  0,0, TXOK, 0,0, 0,0, 1, OK_ID, GOOD ^ 8, "RESULT 1 CAN wrong data accepted"},
    {"wrong ID accepted",                    0,0, TXOK, 0,0, 0,0, 1, 0x554u << 21, GOOD, "RESULT 1 CAN wrong data accepted"},
    {"CAN2 not connected",                   0,0, TERR, 3,0, 0,0, 0, 0, 0, "RESULT E CAN no acknowledge, check CAN2 and its transceiver"},
    {"CAN1 RX not connected",                0,0, TERR, 5,0, 4,0, 0, 0, 0, "RESULT E CAN1 cannot see its own frame, check its transceiver"},
    {"CAN2 TX not connected",                0,0, TERR, 3,5, 0,2, 0, 0, 0, "RESULT E CAN2 cannot drive the bus, check its transceiver"},
    {"CAN2 TX not connected, form error",    0,0, TERR, 3,2, 0,0, 0, 0, 0, "RESULT E CAN2 cannot drive the bus, check its transceiver"},
    {"other node acknowledges, CAN2 silent", 0,0, TXOK, 0,0, 0,0, 0, 0, 0, "RESULT E CAN2 received nothing, check its transceiver"},
    {"bus stuck dominant",                   1,0, 0,    0,0, 0,0, 0, 0, 0, "RESULT E CAN bus stuck dominant, check transceivers and wiring"},
    {"send never finishes",                  0,1, 0,    0,0, 0,0, 0, 0, 0, "RESULT E CAN send never finished"},
    {"clean again after all of these",       0,0, TXOK, 0,0, 0,0, 1, OK_ID, GOOD, "RESULT 0 CAN clean"},
};

int main(void) {
    // bit timing, worked out from the value that goes into BTR
    uint32_t brp = field(CAN_BTR_VALUE, 0, 10) + 1, ts1 = field(CAN_BTR_VALUE, 16, 4) + 1, ts2 = field(CAN_BTR_VALUE, 20, 3) + 1;
    check(16000000 / (brp * (1 + ts1 + ts2)) == 500000 && 16000000 % (brp * (1 + ts1 + ts2)) == 0, "bit rate is exactly 500 kbit/s at 16 MHz");
    check(1000 * (1 + ts1) / (1 + ts1 + ts2) == 875 && !(CAN_BTR_VALUE >> 30), "sample point is 87.5 %, normal mode");

    sc = &scenarios[0];
    set(GPIOA, 0xA8000000u); set(GPIOB, 0x00000280u);     // reset values, with the debug pins
    can_pins(); can_connect(0);
    step();
    check(*raw(GPIOA + 0x24) == 0x00099000u && *raw(GPIOB + 0x24) == 0x00990000u, "PA11, PA12, PB12, PB13 use alternate function 9");
    check((*raw(GPIOA) & 0xFC3FFFFFu) == (0xA8000000u & 0xFC3FFFFFu), "debug pins PA13 and PA14 untouched");

    for (unsigned i = 0; i < sizeof scenarios / sizeof *scenarios; i++) {
        sc = &scenarios[i]; out[0] = 0; int before = resets, v = violations;
        run_can(1); step();
        char what[160]; snprintf(what, sizeof what, "%s -> %s", sc->name, sc->want);
        const char *r = strstr(out, "RESULT ");
        int ok = r && !strncmp(r, sc->want, strlen(sc->want)) && r[strlen(sc->want)] == '\r' && !strstr(r + 1, "RESULT ");
        if (!ok) printf("  got: %s\n", r ? r : "(nothing)");
        check(ok && resets == before + 2 && violations == v, what);
        if (field(*raw(GPIOA), 24, 2) != 1 || field(*raw(GPIOB), 26, 2) != 1) { check(0, "off the bus after the run"); }
    }
    int s = sends; out[0] = 0; run_can(0);
    check(strstr(out, "RESULT E CAN needs the 8 MHz clock") && sends == s, "without the 8 MHz clock nothing is sent");
    check(violations == 0, "no register rule broken");
    if (errors) printf("\n%d TEST(S) FAILED\n", errors); else printf("\nALL TESTS PASSED\n");
    return errors != 0;
}
