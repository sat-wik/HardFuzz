// can.h — CAN fault test for main_multi.c (included there, after its register helpers).
//
// CAN1 sends one fixed frame and CAN2 receives and acknowledges it. A lone CAN node never
// gets an acknowledge, so without CAN2 every frame would end in an error, armed or not.
// Each controller needs its own 3.3 V transceiver (SN65HVD230) on the same bus as J5:
//   CAN1  TX PA12 > D   RX PA11 < R        CAN2  TX PB13 > D   RX PB12 < R
//
// 500 kbit/s, standard ID 0x555, data A5 5A 0F F0, sent once without automatic retry (the
// injector usually misses a retry, so it would arrive intact and hide the fault). The position of
// every bit on the wire is worked out in host/campaigns/gen_can_sweep.py.
//
// Bit positions are counted from the start of the frame, so the clock has to be accurate:
// this needs the 8 MHz crystal clock from the ST-LINK. The internal 16 MHz RC oscillator
// is off by up to 1 % or more, which is a whole bit by the end of the frame.
#pragma once

#define RCC_APB1RSTR REG(0x40023820)
#define CAN1 0x40006400u
#define CAN2 0x40006800u
#define CAN_CLOCKS ((1u<<25)|(1u<<26))        // CAN1, CAN2 in APB1ENR / APB1RSTR
#define CAN_MCR(c)   REG((c)+0x000)
#define CAN_MSR(c)   REG((c)+0x004)
#define CAN_TSR(c)   REG((c)+0x008)
#define CAN_RF0R(c)  REG((c)+0x00C)
#define CAN_ESR(c)   REG((c)+0x018)
#define CAN_BTR(c)   REG((c)+0x01C)
#define CAN_TI0R(c)  REG((c)+0x180)
#define CAN_TDT0R(c) REG((c)+0x184)
#define CAN_TDL0R(c) REG((c)+0x188)
#define CAN_RI0R(c)  REG((c)+0x1B0)
#define CAN_RDT0R(c) REG((c)+0x1B4)
#define CAN_RDL0R(c) REG((c)+0x1B8)
// The filters of both controllers are set through CAN1.
#define CAN_FMR      REG(CAN1+0x200)
#define CAN_FM1R     REG(CAN1+0x204)
#define CAN_FS1R     REG(CAN1+0x20C)
#define CAN_FFA1R    REG(CAN1+0x214)
#define CAN_FA1R     REG(CAN1+0x21C)
#define CAN_FR1(n)   REG(CAN1+0x240+8u*(n))
#define CAN_FR2(n)   REG(CAN1+0x244+8u*(n))

#define MCR_INRQ (1u<<0)
#define MCR_NART (1u<<4)
#define MSR_INAK (1u<<0)
#define MSR_SLAK (1u<<1)
#define TSR_RQCP0 (1u<<0)
#define TSR_TXOK0 (1u<<1)
#define TSR_ALST0 (1u<<2)
#define ESR_LEC(esr) (((esr)>>4)&7u)
#define LEC_UNSET 7u                          // written by us, so any new code stands out

// 16 MHz / 2 = 8 MHz: 16 quanta per bit, 1 + 13 + 2, sampled at 87.5 %. A late sample point
// leaves room for the injector, which starts and ends its window a little after each bit
// boundary. A resync jump of 1 quantum keeps late injected edges from moving the sample point.
#define CAN_BRP 2u
#define CAN_TS1 13u
#define CAN_TS2 2u
#define CAN_SJW 1u
#define CAN_BTR_VALUE (((CAN_SJW-1u)<<24)|((CAN_TS2-1u)<<20)|((CAN_TS1-1u)<<16)|(CAN_BRP-1u))

#define CAN_ID   0x555u
#define CAN_DLC  4u
#define CAN_DATA 0xF00F5AA5u                  // A5 5A 0F F0, first byte lowest

enum { LEC_NONE=0, LEC_STUFF, LEC_FORM, LEC_ACK, LEC_BIT_REC, LEC_BIT_DOM, LEC_CRC };

typedef struct {
    uint8_t done, ok, arb_lost;               // CAN1: request finished, sent, arbitration lost
    uint8_t got, match;                       // CAN2: received a frame, and it is the right one
    uint8_t tx_err, rx_err;                   // first error code of each, 0 = none
    uint8_t tec, rec;                         // CAN1 transmit and CAN2 receive error counters
} can_obs_t;

// Turn what both controllers saw into a verdict: '0' no fault seen, '1' fault detected,
// 'E' the test itself did not work. The injector can only turn recessive bits dominant, so
// a missing acknowledge or a dominant bit that reads back recessive means bad wiring. That
// must not count as a detected fault, nor as a tolerated one.
static char can_verdict(const can_obs_t*o, const char**why){
    if(!o->done){ *why="CAN send never finished"; return 'E'; }
    if(o->tx_err==LEC_BIT_DOM){ *why="CAN1 cannot see its own frame, check its transceiver"; return 'E'; }
    // CAN2 hears the frame but its acknowledge does not reach the bus: it reads its own bit back
    // recessive, or only notices the error flag that CAN1 then sends in the ACK delimiter
    if(o->rx_err==LEC_BIT_DOM || (o->tx_err==LEC_ACK && o->rx_err==LEC_FORM)){ *why="CAN2 cannot drive the bus, check its transceiver"; return 'E'; }
    if(o->tx_err==LEC_ACK && !o->rx_err && !o->got){ *why="CAN no acknowledge, check CAN2 and its transceiver"; return 'E'; }
    if(o->ok){
        if(o->got && o->match) { *why="CAN clean"; return '0'; }
        if(o->got)             { *why="CAN wrong data accepted"; return '1'; }
        if(o->rx_err)          { *why="CAN receiver error"; return '1'; }
        *why="CAN2 received nothing, check its transceiver"; return 'E';
    }
    if(o->got)      { *why="CAN sender error after the frame was received"; return '1'; }
    if(o->arb_lost) { *why="CAN arbitration lost, frame not delivered"; return '1'; }
    switch(o->tx_err){
        case LEC_STUFF:   *why="CAN stuff error, frame not delivered"; return '1';
        case LEC_FORM:    *why="CAN form error, frame not delivered"; return '1';
        case LEC_ACK:     *why="CAN receiver rejected the frame"; return '1';
        case LEC_BIT_REC: *why="CAN bit error, frame not delivered"; return '1';
        case LEC_CRC:     *why="CAN CRC error, frame not delivered"; return '1';
    }
    *why="CAN send failed without an error code"; return 'E';
}

static void can_pins(void){                   // called once; the CAN clocks stay on from here
    RCC_APB1ENR |= CAN_CLOCKS; (void)RCC_APB1ENR;   // read back: errata 2.2.7, wait for the clock
    uint32_t a=AFRH(GPIOA); a&=~((0xFu<<12)|(0xFu<<16)); a|=((9u<<12)|(9u<<16)); AFRH(GPIOA)=a;   // PA11, PA12
    uint32_t b=AFRH(GPIOB); b&=~((0xFu<<16)|(0xFu<<20)); b|=((9u<<16)|(9u<<20)); AFRH(GPIOB)=b;   // PB12, PB13
    // pull-ups on both RX pins, so that a missing transceiver reads as an idle bus
    uint32_t p=PUPDR(GPIOA); p&=~(3u<<22); p|=(1u<<22); PUPDR(GPIOA)=p;
    p=PUPDR(GPIOB); p&=~(3u<<24); p|=(1u<<24); PUPDR(GPIOB)=p;
}

// Hand the four pins to the CAN controllers (1), or hold both TX pins recessive (0).
static void can_connect(int on){
    BSRR(GPIOA)=(1u<<12); BSRR(GPIOB)=(1u<<13);
    uint32_t a=MODER(GPIOA); a&=~((3u<<22)|(3u<<24)); a|=(2u<<22)|((on?2u:1u)<<24); MODER(GPIOA)=a;
    uint32_t b=MODER(GPIOB); b&=~((3u<<24)|(3u<<26)); b|=(2u<<24)|((on?2u:1u)<<26); MODER(GPIOB)=b;
}

static int can_wait(uint32_t c, uint32_t mask, uint32_t want, uint32_t us){
    uint32_t t0=DWT_CYCCNT;
    while((CAN_MSR(c)&mask)!=want) if((DWT_CYCCNT-t0)>us*CLK_MHZ) return 0;
    return 1;
}

// Reset both controllers before every run: that clears the error counters, which would
// otherwise add up over a campaign until CAN1 goes bus-off. Returns 0 or what went wrong.
static const char*can_restart(void){
    can_connect(0);
    RCC_APB1RSTR|=CAN_CLOCKS; RCC_APB1RSTR&=~CAN_CLOCKS;
    CAN_MCR(CAN1)=MCR_INRQ|MCR_NART;          // no automatic retry; also leaves sleep mode
    CAN_MCR(CAN2)=MCR_INRQ;
    if(!can_wait(CAN1,MSR_INAK|MSR_SLAK,MSR_INAK,2000)||!can_wait(CAN2,MSR_INAK|MSR_SLAK,MSR_INAK,2000))
        return "CAN controller does not start";
    CAN_BTR(CAN1)=CAN_BTR_VALUE; CAN_BTR(CAN2)=CAN_BTR_VALUE;

    CAN_FMR|=1u;                              // filter setup; after reset, banks 14 and up are CAN2's
    CAN_FA1R=0; CAN_FM1R=0; CAN_FFA1R=0;      // mask mode, FIFO 0
    CAN_FS1R=(1u<<14); CAN_FR1(14)=0; CAN_FR2(14)=0;   // bank 14: one 32-bit mask, accept all
    CAN_FA1R=(1u<<14);
    CAN_FMR&=~1u;

    can_connect(1);
    CAN_ESR(CAN1)=LEC_UNSET<<4; CAN_ESR(CAN2)=LEC_UNSET<<4;
    CAN_MCR(CAN1)=MCR_NART; CAN_MCR(CAN2)=0;  // join the bus after 11 recessive bits
    if(!can_wait(CAN1,MSR_INAK,0,2000)||!can_wait(CAN2,MSR_INAK,0,2000))
        return "CAN bus stuck dominant, check transceivers and wiring";
    return 0;
}

static void can_first_error(uint32_t c, uint8_t*first){
    uint32_t e=ESR_LEC(CAN_ESR(c));
    if(!*first && e!=LEC_UNSET) *first=(uint8_t)e;
}

static void can_transfer(can_obs_t*o){
    uint32_t t0;
    CAN_TDT0R(CAN1)=CAN_DLC; CAN_TDL0R(CAN1)=CAN_DATA;
    CAN_TI0R(CAN1)=(CAN_ID<<21)|1u;           // request transmission
    // The frame takes 0.16 ms. The first error counts: the ones after it are only echoes.
    t0=DWT_CYCCNT;
    do { can_first_error(CAN1,&o->tx_err); can_first_error(CAN2,&o->rx_err);
         o->done=(CAN_TSR(CAN1)&TSR_RQCP0)!=0;
    } while(!o->done && (DWT_CYCCNT-t0)<5000u*CLK_MHZ);
    // CAN2 needs a few bits more, for example to notice CAN1's error flag
    t0=DWT_CYCCNT;
    do { can_first_error(CAN1,&o->tx_err); can_first_error(CAN2,&o->rx_err);
    } while((DWT_CYCCNT-t0)<200u*CLK_MHZ);

    uint32_t s=CAN_TSR(CAN1);
    o->ok=(s&TSR_TXOK0)!=0; o->arb_lost=(s&TSR_ALST0)!=0;
    o->got=(CAN_RF0R(CAN2)&3u)!=0;
    if(o->got) o->match=(CAN_RI0R(CAN2)>>21)==CAN_ID && !(CAN_RI0R(CAN2)&6u)   // no IDE, no RTR
                      && (CAN_RDT0R(CAN2)&0xFu)==CAN_DLC && CAN_RDL0R(CAN2)==CAN_DATA;
    o->tec=(uint8_t)(CAN_ESR(CAN1)>>16); o->rec=(uint8_t)(CAN_ESR(CAN2)>>24);
}

static void run_can(int clock_ok){
    static const char*const err[7]={"no error","stuff error","form error","no acknowledge",
        "bit error (sent recessive, read dominant)","bit error (sent dominant, read recessive)","CRC error"};
    can_obs_t o={0}; const char*why;
    uputs("\r\n[CAN] ID 0x555, 4 bytes, 500 kbit/s, CAN1 to CAN2\r\n");
    if(!clock_ok){ emit('E',"CAN needs the 8 MHz clock from the ST-LINK"); return; }
    why=can_restart();
    if(why){ can_connect(0); emit('E',why); return; }
    can_transfer(&o);
    can_connect(0);                           // stay off the bus between runs
    uputs("  CAN1 sent: ");     uputs(o.ok?"yes":"no");
    uputs(", ");                uputs(o.arb_lost?"arbitration lost":err[o.tx_err]);
    uputs(", error count ");    udec(o.tec);
    uputs("\r\n  CAN2 received: "); uputs(o.got?(o.match?"yes":"wrong frame"):"no");
    uputs(", ");                uputs(err[o.rx_err]);
    uputs(", error count ");    udec(o.rec); uputs("\r\n");
    char code=can_verdict(&o,&why);
    emit(code,why);
}
