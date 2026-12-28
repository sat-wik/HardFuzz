`timescale 1ns / 1ps
//
// tb_can_campaign.v — what two real CAN nodes do when the HardFuzz board forces the bus.
//
// Node A transmits, node B receives and acknowledges, hardfuzz_v1_top (default parameters)
// is the injector. All three sit on a wired-AND bus, each behind a transceiver delay and
// each with its own clock. The node (module can_node, below) is a behavioural CAN 2.0A
// controller: bit timing with hard sync and resync, stuffing, CRC-15, arbitration, ACK,
// error and overload frames, TEC/REC. It makes its own bit stream while it sends.
//
// One line per case:
//   CASE,<bit>,<width>,<tx>,<rx>,<corrupt_count>
//     tx: ok arb bit_rec bit_dom stuff form crc ack     what node A saw first
//     rx: ok baddata none stuff form crc bit            what node B saw first
//   bit_rec = sent recessive, read dominant. bit_dom = sent dominant, read recessive.
//   <bit> counts bits on the wire from SOF = 0, stuff bits included, as the FPGA does.
// AMBIG,<bit>,<width>,<tx>,<rx> follows a case where the standard gives two error types for
// the same bit. It holds the other type; a real controller may report either one.
//
// Every case is checked against predict(), which works on the bit string only: no clocks,
// no delays, no node model.
//
// Run:
//   ./sim/run_icarus.sh tb_can_campaign                 short run with self-checks
//   vvp build/sim/tb_can_campaign.out +SWEEP            every bit, widths 1 2 6 8
//   vvp build/sim/tb_can_campaign.out +MEAS             timing, clock error, back-to-back
// Options, for all modes: +PPM_A=n +PPM_B=n +PPM_F=n (clock error, + is fast), +DLY=ns
// (transceiver delay, driver + receiver), +TEC=n (node A's error counter before each case,
// 128 or more is error-passive), +TXSYNC (see can_node), +SEED=n, +DETAIL, +VCD.
//

// ============================================================================
// Behavioural CAN 2.0A node. The testbench sets its variables directly.
//
// One tick per time quantum. A bit is SYNC (tq 0), TS1 (1..TS1), TS2. The input is sampled
// at the end of TS1. The next level is decided there and driven when the next bit starts.
// Only standard frames: the IDE bit is taken as a reserved bit, as CAN 2.0A says.
// ============================================================================
module can_node #(
    parameter integer TS1 = 13,
    parameter integer TS2 = 2,
    parameter integer SJW = 1
) (
    input  wire rxd,                        // 1 = recessive
    output reg  txd
);
    // result codes, shared with the testbench
    localparam integer R_NONE = 0, R_OK = 1, R_ARB = 2, R_BREC = 3, R_BDOM = 4, R_STUFF = 5,
                       R_FORM = 6, R_CRC = 7, R_ACK = 8;
    localparam integer INTEG = 0, IDLE = 1, FRAME = 2, FLAG = 3, FLAGEND = 4, DELIM = 5,
                       IFS = 6, SUSPEND = 7, BUSOFF = 8;
    localparam integer F_STUFFED = 0, F_CRCDEL = 1, F_ACK = 2, F_ACKDEL = 3, F_EOF = 4;

    // ---- settings ------------------------------------------------------------
    reg        on       = 1'b1;             // 0 = node not on the bus
    reg        rx_stuck = 1'b0;             // 1 = RXD reads recessive whatever the bus does
    integer    rx_flip  = -1;               // wire bit that only this node reads inverted
    real       err_ppm  = 0.0;              // clock error, + = fast
    real       phase_add = 0.0;             // one-time shift of the clock, in ns
    // CAN 2.0: a transmitter ignores every edge with a positive phase error. Later texts
    // say this only for a dominant bit. 1 selects the later rule.
    reg        tx_sync_rec = 1'b0;
    reg        oneshot  = 1'b1;             // 0 = send again after an error or lost arbitration
    integer    tx_left  = 0;                // frames to send
    integer    gap_bits = 0;                // idle bits before a frame, on top of intermission
    reg [10:0] tx_id    = 11'h000;
    reg [3:0]  tx_dlc   = 4'd0;
    reg [63:0] tx_data  = 64'd0;            // byte 0 in the top 8 bits

    // ---- results -------------------------------------------------------------
    integer    tx_res = 0, rx_res = 0;      // first outcome as transmitter / as receiver
    integer    err_idx = -1;                // wire bit of the first error
    integer    n_ok = 0, n_arb = 0, n_err = 0, n_rx = 0, n_ovl = 0, n_txfail = 0;
    integer    tec = 0, rec = 0;
    reg [10:0] rx_id;  reg [3:0] rx_dlc;  reg [63:0] rx_data;  reg rx_rtr;
    real       t_sof = 0;                   // start of the last SOF this node sent
    real       t_samp [0:255];              // sample time of each wire bit

    // ---- state ---------------------------------------------------------------
    integer    state = INTEG, fld = 0, tqc = 0, ext = 0, cnt = 0, pos = 0, crc_at = 99;
    integer    run = 0, k = 0, widx = 255, idle_cnt = 0;
    reg        sampled = 1'b0, synced = 1'b0, last_samp = 1'b1, rx_prev = 1'b1, tx_next = 1'b1;
    reg        transmitter = 1'b0, lastb = 1'b1, crc_bad = 1'b0, passive_ack = 1'b0;
    reg        flag_passive = 1'b0, flag_ovl = 1'b0, flag_last = 1'b1, sending = 1'b0;
    reg        start_early = 1'b0;
    reg [14:0] crc = 0, crc_rx = 0;
    real       t_next = 0;

    // CRC-15, one bit at a time, as in the CAN 2.0 text
    function [14:0] crc_step(input [14:0] c, input b);
        crc_step = {c[13:0], 1'b0} ^ ((c[14] ^ b) ? 15'h4599 : 15'h0000);
    endfunction

    // unstuffed bit p of the frame to send; only called while p < crc_at + 15
    function tx_bit(input integer p);
        if      (p == 0)          tx_bit = 1'b0;                      // SOF
        else if (p <= 11)         tx_bit = tx_id[11 - p];
        else if (p <= 14)         tx_bit = 1'b0;                      // RTR, IDE, r0
        else if (p <= 18)         tx_bit = tx_dlc[18 - p];
        else if (p <  crc_at)     tx_bit = tx_data[63 - (p - 19)];
        else                      tx_bit = crc[14 - (p - crc_at)];
    endfunction

    task clear_results;
        begin
            tx_res = R_NONE; rx_res = R_NONE; err_idx = -1;
            n_ok = 0; n_arb = 0; n_err = 0; n_rx = 0; n_ovl = 0; n_txfail = 0;
        end
    endtask
    task reinit;                            // like leaving the controller's init mode
        begin
            clear_results;
            state = INTEG; run = 0; tec = 0; rec = 0; tx_left = 0; gap_bits = 0;
            transmitter = 1'b0; sending = 1'b0; tx_next = 1'b1; txd = 1'b1; widx = 255;
        end
    endtask

    task start_flag(input ovl);
        begin
            state = FLAG; k = 0; flag_ovl = ovl; flag_passive = !ovl && (tec > 127 || rec > 127);
            tx_next = flag_passive;
            if (ovl) n_ovl = n_ovl + 1;
            if (tec > 255) begin state = BUSOFF; tx_next = 1'b1; end
        end
    endtask

    task end_tx(input integer res);         // this attempt is over
        begin
            if (tx_res == R_NONE) tx_res = res;
            sending = 1'b0;
            if (res == R_OK) begin
                n_ok = n_ok + 1;
                if (tec > 0) tec = tec - 1;
            end
            if ((res == R_OK || oneshot) && tx_left > 0) tx_left = tx_left - 1;
        end
    endtask

    task error(input integer typ);
        begin
            n_err = n_err + 1;
            if (err_idx < 0) err_idx = widx;
            passive_ack = 1'b0;
            if (transmitter) begin
                if (typ == R_ACK && tec > 127) passive_ack = 1'b1;
                else if (!(typ == R_STUFF && pos <= 12)) tec = tec + 8;
                if (sending) begin n_txfail = n_txfail + 1; end_tx(typ); end
            end else begin
                rec = rec + ((state == FLAG) ? 8 : 1);
                if (rx_res == R_NONE) rx_res = typ;
            end
            start_flag(1'b0);
        end
    endtask

    // Bit 0 of a frame. `mine`: this node sends the SOF itself.
    task frame_begin(input mine);
        begin
            state = FRAME; fld = F_STUFFED; pos = 0; cnt = 0; lastb = 1'b1; widx = 0;
            crc = 15'd0; crc_rx = 15'd0; crc_bad = 1'b0; crc_at = 99;
            rx_id = 11'd0; rx_dlc = 4'd0; rx_data = 64'd0; rx_rtr = 1'b0;
            transmitter = mine; sending = mine;
        end
    endtask

    task frame_sample(input b, input check_tx);
        reg stuff, done; integer nb; begin
            done  = 1'b0;
            stuff = (fld == F_STUFFED || fld == F_CRCDEL) && cnt == 5;
            // --- what I sent against what I read ---
            if (check_tx && txd !== b) begin
                if (!txd) begin error(R_BDOM); done = 1'b1; end
                else if (transmitter && pos >= 1 && pos <= 12 && fld == F_STUFFED) begin
                    if (stuff) begin error(R_STUFF); done = 1'b1; end
                    else begin                              // arbitration lost: now a receiver
                        n_arb = n_arb + 1; end_tx(R_ARB); transmitter = 1'b0;
                    end
                end else if (transmitter && fld != F_ACK) begin
                    error(R_BREC); done = 1'b1;
                end
            end
            // --- receive ---
            if (!done) begin
                if (stuff) begin
                    if (b == lastb) begin error(R_STUFF); done = 1'b1; end
                    else begin cnt = 1; lastb = b; end
                end else case (fld)
                    F_STUFFED: begin
                        cnt = (b == lastb) ? cnt + 1 : 1; lastb = b;
                        if (pos < crc_at) crc = crc_step(crc, b);
                        if      (pos >= 1 && pos <= 11) rx_id  = {rx_id[9:0], b};
                        else if (pos == 12)             rx_rtr = b;
                        else if (pos >= 15 && pos <= 18) begin
                            rx_dlc = {rx_dlc[2:0], b};
                            if (pos == 18) begin
                                nb = rx_rtr ? 0 : (rx_dlc > 8) ? 8 : rx_dlc;
                                crc_at = 19 + 8*nb;
                            end
                        end
                        else if (pos >= 19 && pos < crc_at) rx_data[63 - (pos-19)] = b;
                        else if (pos >= crc_at)         crc_rx = {crc_rx[13:0], b};
                        pos = pos + 1;
                        if (pos == crc_at + 15) fld = F_CRCDEL;
                    end
                    F_CRCDEL:
                        if (!b) begin error(R_FORM); done = 1'b1; end
                        else begin
                            // The mismatch is known here, but its error flag has to wait
                            // until after the ACK delimiter.
                            if (!transmitter && crc_rx != crc) begin
                                crc_bad = 1'b1;
                                if (err_idx < 0)      err_idx = widx;
                                if (rx_res == R_NONE) rx_res  = R_CRC;
                            end
                            fld = F_ACK;
                        end
                    F_ACK:
                        if (transmitter && b) begin error(R_ACK); done = 1'b1; end
                        else fld = F_ACKDEL;
                    F_ACKDEL:
                        if (!b)           begin error(R_FORM); done = 1'b1; end
                        else if (crc_bad) begin error(R_CRC);  done = 1'b1; end
                        else begin fld = F_EOF; k = 0; end
                    default: begin                          // EOF; a sender's 0 is caught above
                        k = k + 1;
                        if (!b) begin
                            done = 1'b1;
                            if (k == 7) start_flag(1'b1);   // last bit: overload, not an error
                            else        error(R_FORM);
                        end else if (k == 6 && !transmitter) begin
                            n_rx = n_rx + 1;                // valid for a receiver from here on
                            if (rx_res == R_NONE) rx_res = R_OK;
                            if (rec > 127) rec = 127; else if (rec > 0) rec = rec - 1;
                        end else if (k == 7) begin
                            if (transmitter) end_tx(R_OK);
                            state = IFS; k = 0; done = 1'b1; tx_next = 1'b1;
                        end
                    end
                endcase
            end
            // --- what to send next ---
            if (!done) begin
                tx_next = 1'b1;
                if (transmitter) begin
                    if (cnt == 5 && (fld == F_STUFFED || fld == F_CRCDEL)) tx_next = ~lastb;
                    else if (fld == F_STUFFED)                             tx_next = tx_bit(pos);
                end else if (fld == F_ACK && !crc_bad)                     tx_next = 1'b0;
            end
        end
    endtask

    task bus_free;                          // the bus is idle after this recessive bit
        begin
            state = IDLE;
            if (tx_left > 0 && idle_cnt >= gap_bits) begin
                frame_begin(1'b1); widx = -1; tx_next = 1'b0;      // widx is 0 when SOF is sampled
            end
        end
    endtask
    task foreign_sof;                       // somebody else sent SOF; join if I have a frame
        begin frame_begin(tx_left > 0); frame_sample(1'b0, 1'b0); end
    endtask

    task sample(input b);
        begin
            if (widx >= 0) t_samp[widx] = $realtime;
            case (state)
                INTEG: begin run = b ? run + 1 : 0; if (run >= 11) begin idle_cnt = 0; bus_free; end end
                IDLE:  if (!b) begin widx = 0; t_samp[0] = $realtime; foreign_sof; end
                       else begin idle_cnt = idle_cnt + 1; bus_free; end
                FRAME: frame_sample(b, 1'b1);
                FLAG: begin
                    k = k + 1;
                    if (flag_passive) begin                 // done after 6 equal bits
                        if (passive_ack && !b) begin tec = tec + 8; passive_ack = 1'b0; end
                        if (k > 1 && b != flag_last) k = 1;
                        flag_last = b;
                    end else if (b) error(R_BDOM);
                    if (state == FLAG && k == 6) begin state = FLAGEND; tx_next = 1'b1; run = 0; end
                end
                FLAGEND:                                    // wait for the first recessive bit
                    if (b) begin state = DELIM; k = 1; end
                    else begin
                        run = run + 1;
                        if (!transmitter && run == 1 && !flag_ovl) rec = rec + 8;
                        if (run % 8 == 0) begin
                            if (transmitter) tec = tec + 8; else rec = rec + 8;
                        end
                        if (tec > 255) state = BUSOFF;
                    end
                DELIM: begin
                    k = k + 1;
                    if (!b) begin if (k == 8) start_flag(1'b1); else error(R_FORM); end
                    else if (k == 8) begin state = IFS; k = 0; end
                end
                IFS: begin
                    k = k + 1; idle_cnt = 0;
                    if (!b) begin
                        if (k == 3) begin widx = 0; t_samp[0] = $realtime; foreign_sof; end
                        else start_flag(1'b1);
                    end else if (k == 3) begin
                        if (transmitter && tec > 127) begin state = SUSPEND; k = 0; end
                        else bus_free;
                    end
                end
                SUSPEND: begin
                    k = k + 1;
                    if (!b) begin widx = 0; t_samp[0] = $realtime; foreign_sof; end
                    else if (k == 8) bus_free;
                end
                default: tx_next = 1'b1;                    // BUSOFF: stays off until reinit
            endcase
            if (widx < 255) widx = widx + 1;
        end
    endtask

    task tick;
        reg rx, fall; begin
            rx   = rx_stuck | rxd;
            fall = rx_prev & ~rx;                           // it happened in the tq that just ended
            rx_prev = rx;
            start_early = 1'b0;
            if (fall && !synced && last_samp) begin
                synced = 1'b1;
                if (state == IDLE || state == SUSPEND || state == INTEG || (state == IFS && k >= 1)) begin
                    tqc = 0; ext = 0; sampled = 1'b0;       // hard sync: that tq was SYNC
                end else if (!sampled) begin
                    if (tqc > 0 && (!transmitter || (tx_sync_rec && txd)))
                        ext = (tqc < SJW) ? tqc : SJW;      // late edge: longer TS1
                end else begin                              // early edge: shorter TS2
                    if (1+TS1+ext+TS2 - tqc <= SJW) begin start_early = 1'b1; tqc = 1+TS1+ext+TS2; end
                    else tqc = tqc + SJW;
                end
            end
            tqc = tqc + 1;
            if (!sampled && tqc == 1+TS1+ext) begin
                sampled = 1'b1; synced = 1'b0;
                last_samp = rx ^ (rx_flip == widx && state == FRAME);
                sample(last_samp);
            end else if (sampled && tqc >= 1+TS1+ext+TS2) begin
                tqc = start_early ? 1 : 0; ext = 0; sampled = 1'b0;
                if (state == FRAME && widx == 0 && !tx_next) t_sof = $realtime;
                txd = tx_next;
            end
        end
    endtask

    real tq_ns = 125.0;
    always @(err_ppm) tq_ns = 125.0 / (1.0 + err_ppm*1.0e-6);
    initial txd = 1'b1;
    always begin
        t_next = t_next + phase_add + tq_ns;
        phase_add = 0.0;
        #(t_next - $realtime);
        if (on) tick;
        else begin txd = 1'b1; tx_next = 1'b1; state = INTEG; run = 0; rx_prev = 1'b1; end
    end
endmodule

// ============================================================================
module tb_can_campaign;
    localparam integer CLK_HZ     = 12_000_000;
    localparam integer BAUD       = 115_200;
    localparam real    CLK_NS     = 1.0e9 / CLK_HZ;
    localparam real    UART_NS    = 1.0e9 / BAUD;
    localparam real    CAN_BIT_NS = 2000.0;

    localparam [10:0]  ID         = 11'h555;
    localparam [3:0]   DLC        = 4'd4;
    localparam [63:0]  DATA       = 64'hA55A0FF0_00000000;

    integer errors = 0;
    integer seed   = 1;
    reg     detail = 1'b0;

    // ---- FPGA clock, with its own error --------------------------------------
    reg  clk = 1'b0;
    real f_ppm = 0.0, f_next = 0.0, f_half = 0.5*CLK_NS;
    always @(f_ppm) f_half = 0.5*CLK_NS / (1.0 + f_ppm*1.0e-6);
    always begin
        f_next = f_next + f_half;
        #(f_next - $realtime) clk = ~clk;
    end

    // ---- bus: every device drives and reads it through its transceiver -------
    real t_drv = 52.5, t_rcv = 52.5;                // 105 ns loop delay
    wire a_txd, b_txd, f_txd;
    reg  a_drv = 1'b1, b_drv = 1'b1, f_drv = 1'b1;
    reg  a_rxd = 1'b1, b_rxd = 1'b1, f_rxd = 1'b1;
    reg  f_seen = 1'b1;                             // the FPGA's share of what a node reads
    always @(a_txd) a_drv <= #(t_drv) a_txd;
    always @(b_txd) b_drv <= #(t_drv) b_txd;
    always @(f_txd) f_drv <= #(t_drv) f_txd;
    wire can_bus = a_drv & b_drv & f_drv;
    always @(can_bus) begin
        a_rxd <= #(t_rcv) can_bus; b_rxd <= #(t_rcv) can_bus; f_rxd <= #(t_rcv) can_bus;
    end
    always @(f_drv) f_seen <= #(t_rcv) f_drv;

    can_node a (.rxd(a_rxd), .txd(a_txd));
    can_node b (.rxd(b_rxd), .txd(b_txd));

    // ---- device under test, default parameters -------------------------------
    reg  host_txd = 1'b1; wire host_rxd;
    wire spi_miso, i2c_scl, i2c_sda, trig_out, led_arm;
    pullup(i2c_scl); pullup(i2c_sda); pullup(spi_miso);
    hardfuzz_v1_top dut (
        .clk12(clk), .host_txd(host_txd), .host_rxd(host_rxd), .ft_uart_tx(1'b1), .ft_uart_rx(),
        .spi_sclk(1'b0), .spi_cs(1'b1), .spi_mosi(1'b0), .spi_miso(spi_miso), .spi_miso_oe(),
        .spio_sclk(), .spio_cs(), .spio_mosi(), .spio_miso(1'b1),
        .i2c_scl(i2c_scl), .i2c_sda(i2c_sda), .can_rxd(f_rxd), .can_txd(f_txd),
        .uart_trx(1'b1), .uart_ttx(), .uart2_rx(1'b1), .uart2_tx(),
        .trig_in(1'b0), .trig_out(trig_out), .led_hb(), .led_arm(led_arm));

    // ---- monitors ------------------------------------------------------------
    integer force_cnt = 0;                          // dominant windows seen on can_txd
    real    t_fs = 0, t_fe = 0;                     // last window, as a node's RXD sees it
    always @(negedge f_txd)  if ($realtime > 0) force_cnt = force_cnt + 1;
    always @(negedge f_seen) t_fs = $realtime;
    always @(posedge f_seen) t_fe = $realtime;
    real t_afall = 0, a_low = 0;                    // length of A's last dominant pulse
    always @(negedge a_txd) t_afall = $realtime;
    always @(posedge a_txd) a_low = $realtime - t_afall;
    real t_rise = 0, rec_len = 0;                   // recessive time before the last falling edge
    always @(posedge f_rxd) t_rise = $realtime;

    // ---- helpers -------------------------------------------------------------
    task check(input ok, input [8*110-1:0] what);
        begin
            if (ok === 1'b1) $display("PASS: %0s", what);
            else begin $display("FAIL: %0s", what); errors = errors + 1; end
        end
    endtask
    task uart_send(input [7:0] d);
        integer i; begin
            host_txd = 1'b0; #(UART_NS);
            for (i = 0; i < 8; i = i + 1) begin host_txd = d[i]; #(UART_NS); end
            host_txd = 1'b1; #(UART_NS);
        end
    endtask
    task uart_recv(output [7:0] d);
        integer i; begin
            @(negedge host_rxd); #(UART_NS*1.5);
            for (i = 0; i < 8; i = i + 1) begin d[i] = host_rxd; #(UART_NS); end
        end
    endtask
    task reg_write(input [7:0] ad, input [7:0] d);
        begin uart_send(8'h57); uart_send(ad); uart_send(d); end
    endtask
    task reg_read(input [7:0] ad, output [7:0] d);
        begin fork begin uart_send(8'h52); uart_send(ad); end uart_recv(d); join end
    endtask
    task read16(input [7:0] ad, output [15:0] v);
        reg [7:0] lo, hi; begin
            reg_read(ad, lo); reg_read(ad + 8'd1, hi); v = {hi, lo};
        end
    endtask
    // the host's order: off, protocol, parameters, on
    task arm_can(input [15:0] target, input [7:0] w);
        begin
            reg_write(8'd0, 8'd0); reg_write(8'd4, 8'd2);
            reg_write(8'd1, target[7:0]); reg_write(8'd2, target[15:8]);
            reg_write(8'd3, w);    reg_write(8'd0, 8'd1);
        end
    endtask
    task arm_spi;                                   // frame 5, bit 3
        begin
            reg_write(8'd0, 8'd0); reg_write(8'd4, 8'd0);
            reg_write(8'd1, 8'd5); reg_write(8'd2, 8'd0);
            reg_write(8'd3, 8'd3); reg_write(8'd0, 8'd1);
        end
    endtask

    function [8*8-1:0] txname(input integer r);
        case (r)
            1: txname = "ok";    2: txname = "arb";   3: txname = "bit_rec"; 4: txname = "bit_dom";
            5: txname = "stuff"; 6: txname = "form";  7: txname = "crc";     8: txname = "ack";
            default: txname = "none";
        endcase
    endfunction
    function [8*8-1:0] rxname(input integer r);     // 9 = accepted, but wrong content
        case (r)
            1: rxname = "ok";    3, 4: rxname = "bit"; 5: rxname = "stuff"; 6: rxname = "form";
            7: rxname = "crc";   9: rxname = "baddata";
            default: rxname = "none";
        endcase
    endfunction

    // ---- the frame, built without the node model -----------------------------
    // CRC by long division of the whole message by x^15+x^14+x^10+x^8+x^7+x^4+x^3+1.
    localparam integer FL_SOF = 0, FL_ID = 1, FL_RTR = 2, FL_CTRL = 3, FL_DATA = 4, FL_CRC = 5,
                       FL_CRCDEL = 6, FL_ACK = 7, FL_ACKDEL = 8, FL_EOF = 9;
    reg     raw  [0:127];  reg div [0:127];
    reg     wbit [0:255];                           // on the wire, ACK slot as node A sends it
    reg     wstf [0:255];                           // 1 = stuff bit
    integer wfld [0:255];
    integer nraw, nwire, i_crcdel, i_ack, i_ackdel, i_eof1, i_last;
    reg [14:0] ref_crc;
    function [8*8-1:0] fldname(input integer f);
        case (f)
            0: fldname = "SOF";  1: fldname = "ID";     2: fldname = "RTR"; 3: fldname = "CTRL";
            4: fldname = "DATA"; 5: fldname = "CRC";    6: fldname = "CRCDEL"; 7: fldname = "ACK";
            8: fldname = "ACKDEL"; default: fldname = "EOF";
        endcase
    endfunction
    task put(input v, input s, input integer f);
        begin wbit[nwire] = v; wstf[nwire] = s; wfld[nwire] = f; nwire = nwire + 1; end
    endtask
    task build_frame;
        integer i, j, m, same; reg [15:0] g; reg prev; begin
            m = 0;
            raw[m] = 1'b0; m = m + 1;
            for (i = 10; i >= 0; i = i - 1) begin raw[m] = ID[i]; m = m + 1; end
            for (i = 0; i < 3; i = i + 1)   begin raw[m] = 1'b0;  m = m + 1; end
            for (i = 3; i >= 0; i = i - 1)  begin raw[m] = DLC[i]; m = m + 1; end
            for (i = 0; i < 8*DLC; i = i + 1) begin raw[m] = DATA[63-i]; m = m + 1; end
            for (i = 0; i < m + 15; i = i + 1) div[i] = (i < m) ? raw[i] : 1'b0;
            g = 16'b1100_0101_1001_1001;
            for (i = 0; i < m; i = i + 1)
                if (div[i]) for (j = 0; j < 16; j = j + 1) div[i+j] = div[i+j] ^ g[15-j];
            for (i = 0; i < 15; i = i + 1) begin raw[m+i] = div[m+i]; ref_crc[14-i] = div[m+i]; end
            nraw = m + 15; nwire = 0; same = 0; prev = 1'b1;
            for (i = 0; i < nraw; i = i + 1) begin
                j = (i == 0) ? FL_SOF : (i <= 11) ? FL_ID : (i == 12) ? FL_RTR :
                    (i <= 18) ? FL_CTRL : (i < m) ? FL_DATA : FL_CRC;
                put(raw[i], 1'b0, j);
                same = (raw[i] === prev) ? same + 1 : 1; prev = raw[i];
                if (same == 5) begin put(~prev, 1'b1, j); prev = ~prev; same = 1; end
            end
            i_crcdel = nwire; put(1'b1, 1'b0, FL_CRCDEL);
            i_ack    = nwire; put(1'b1, 1'b0, FL_ACK);
            i_ackdel = nwire; put(1'b1, 1'b0, FL_ACKDEL);
            i_eof1   = nwire; for (i = 0; i < 7; i = i + 1) put(1'b1, 1'b0, FL_EOF);
            i_last   = nwire - 1;
        end
    endtask

    // ---- bit-string prediction for one case ----------------------------------
    integer tec_start = 0;                          // node A's TEC before each case
    // alt_*: the other error type the standard allows for the same bit, or 0
    integer p_tx, p_rx, alt_tx, alt_rx;
    task predict(input integer t, input integer w);
        integer i, hit, same, n; reg v, prev; begin
            hit = -1; alt_tx = 0; alt_rx = 0;
            for (i = t; i < t + w && i <= i_last; i = i + 1)
                if (hit < 0 && wbit[i] && i != i_ack) hit = i;
            if (hit < 0) begin p_tx = 1; p_rx = 1; end
            else begin
                p_tx = (wfld[hit] == FL_ID || wfld[hit] == FL_RTR) ? (wstf[hit] ? 5 : 2) : 3;
                if (hit >= i_crcdel) begin
                    alt_tx = 6;
                    p_rx = (hit == i_last) ? 1 : 6;     // last EOF bit: already accepted
                end else begin
                    // B's view: right up to `hit`, then A's error flag. The bus is empty instead
                    // if A lost arbitration or is error-passive (its flag is recessive).
                    // Look for 6 equal bits before the CRC delimiter.
                    p_rx = 0; same = 0; n = 0; prev = 1'b1;
                    for (i = 0; i < hit + 20 && p_rx == 0; i = i + 1) begin
                        if (i < hit)         v = wbit[i];
                        else if (p_tx != 2 && tec_start < 128)
                                             v = !(i <= hit + 6 || i < t + w);
                        else                 v = !(i == hit || i < t + w);
                        if (same == 5) begin
                            if (v === prev) begin
                                p_rx = 5;
                                if (n == nraw) alt_rx = 7;  // the whole CRC is in, and wrong
                            end
                            same = 1; prev = v;
                        end else if (n == nraw) begin   // this is the CRC delimiter
                            p_rx = v ? 7 : 6;
                            if (!v) alt_rx = 7;         // the CRC is wrong as well
                        end else begin
                            same = (v === prev) ? same + 1 : 1; prev = v; n = n + 1;
                        end
                    end
                end
            end
        end
    endtask

    // ---- one frame -----------------------------------------------------------
    task settle;                                    // until both nodes are idle again
        integer guard; begin
            guard = 0; #(CAN_BIT_NS);
            while (guard < 2000 && !((a.state == 1 || a.state == 8 || !a.on) && a.tx_left == 0 &&
                                     (b.state == 1 || b.state == 8 || !b.on) && b.tx_left == 0)) begin
                #(CAN_BIT_NS); guard = guard + 1;
            end
            if (guard == 2000) begin $display("FAIL: bus did not settle"); errors = errors + 1; end
            #(CAN_BIT_NS*14);
        end
    endtask
    task fresh;                                     // both nodes from reset, new clock phases
        begin
            a.reinit; b.reinit;
            a.phase_add = $urandom(seed) % 2000; b.phase_add = $urandom(seed) % 2000;
        end
    endtask
    task one_frame; begin a.tx_left = 1; settle; end endtask

    integer r_tx, r_rx, r_cnt;                      // result of the last case
    reg [7:0] cnt0, cnt1;
    task judge;
        begin
            r_tx = a.tx_res; r_rx = b.rx_res;
            if (r_rx == 1 && (b.rx_id !== ID || b.rx_dlc !== DLC || b.rx_rtr !== 1'b0 ||
                              b.rx_data[63:32] !== DATA[63:32])) r_rx = 9;
        end
    endtask

    integer n_case = 0, n_bad = 0;
    task run_case(input integer t, input integer w);
        begin
            fresh;
            arm_can(t[15:0], w[7:0]);
            a.tec = tec_start;
            reg_read(8'h80, cnt0);
            one_frame; judge;
            reg_read(8'h80, cnt1); cnt1 = cnt1 - cnt0; r_cnt = cnt1;    // low byte is enough
            $display("CASE,%0d,%0d,%0s,%0s,%0d", t, w, txname(r_tx), rxname(r_rx), r_cnt);
            predict(t, w);
            if (alt_tx != 0 || alt_rx != 0)
                $display("AMBIG,%0d,%0d,%0s,%0s", t, w, txname(alt_tx ? alt_tx : p_tx),
                         rxname(alt_rx ? alt_rx : p_rx));
            if (detail)
                $display("DETAIL,%0d,%0d,%0s%0s,sent=%0d,a_err_at=%0d,b_err_at=%0d,a_tec=%0d,a_rec=%0d,b_rec=%0d,a_ovl=%0d,b_ovl=%0d",
                         t, w, fldname(wfld[t]), wstf[t] ? "/stuff" : "", wbit[t], a.err_idx,
                         b.err_idx, a.tec, a.rec, b.rec, a.n_ovl, b.n_ovl);
            n_case = n_case + 1;
            if (r_tx != p_tx || r_rx != p_rx || r_cnt != 1) begin
                n_bad = n_bad + 1;
                if (n_bad <= 20)
                    $display("  mismatch: bit %0d width %0d, bit-string prediction is %0s,%0s,1",
                             t, w, txname(p_tx), rxname(p_rx));
            end
        end
    endtask

    // The bus of one clean frame, sampled mid-bit by an ideal clock from the SOF edge
    reg [255:0] cap;
    task capture;
        integer i; begin
            @(negedge can_bus); #(CAN_BIT_NS/2.0);
            for (i = 0; i < nwire; i = i + 1) begin cap[i] = can_bus; #(CAN_BIT_NS); end
        end
    endtask

    // ---- timing of the forced window -----------------------------------------
    // For a window on wire bits t..t+w-1: how late it starts and ends against node A's own bit
    // boundaries (A's TXD), as A's RXD sees it, and the distance to the sample points.
    real ls_min, ls_max, le_min, le_max, ms_a, me_a, mn_a, ms_b, me_b, mn_b;
    function real rmin(input real x, input real y); rmin = (x < y) ? x : y; endfunction
    function real rmax(input real x, input real y); rmax = (x > y) ? x : y; endfunction
    task measure(input integer t, input integer w, input integer n);
        integer i; real d; begin
            ls_min = 1e9; ls_max = -1e9; le_min = 1e9; le_max = -1e9;
            ms_a = 1e9; me_a = 1e9; mn_a = 1e9; ms_b = 1e9; me_b = 1e9; mn_b = 1e9;
            arm_can(t[15:0], w[7:0]);
            for (i = 0; i < n; i = i + 1) begin
                fresh; a.phase_add = (i*114) % 2000; b.phase_add = (i*201) % 2000;
                #(CAN_BIT_NS*14); one_frame;
                d = t_fs - (a.t_sof + t * CAN_BIT_NS / (1.0 + a.err_ppm*1.0e-6));
                ls_min = rmin(ls_min, d); ls_max = rmax(ls_max, d);
                d = t_fe - (a.t_sof + (t+w) * CAN_BIT_NS / (1.0 + a.err_ppm*1.0e-6));
                le_min = rmin(le_min, d); le_max = rmax(le_max, d);
                ms_a = rmin(ms_a, a.t_samp[t]     - t_fs);  ms_b = rmin(ms_b, b.t_samp[t]     - t_fs);
                me_a = rmin(me_a, t_fe - a.t_samp[t+w-1]);  me_b = rmin(me_b, t_fe - b.t_samp[t+w-1]);
                mn_a = rmin(mn_a, a.t_samp[t+w]   - t_fe);  mn_b = rmin(mn_b, b.t_samp[t+w]   - t_fe);
            end
        end
    endtask
    // which wire bits of node A sampled the forced level
    integer h_first, h_num;
    task hits;
        integer i; begin
            h_first = -1; h_num = 0;
            for (i = 0; i < 200; i = i + 1)
                if (i < a.widx && a.t_samp[i] > t_fs && a.t_samp[i] <= t_fe) begin
                    if (h_first < 0) h_first = i;
                    h_num = h_num + 1;
                end
        end
    endtask

    // ---- back-to-back frames -------------------------------------------------
    integer bb_sent, bb_seen; real bb_rec, bb_max = 0;
    always @(negedge f_rxd) begin
        rec_len = $realtime - t_rise;
        if (rec_len > 8*CAN_BIT_NS && rec_len < bb_rec) bb_rec = rec_len;
        if (rec_len < 14*CAN_BIT_NS && rec_len > bb_max) bb_max = rec_len;
    end
    task back_to_back(input integer n, input integer gap);
        reg [15:0] f0, f1; begin
            fresh; read16(8'h82, f0);
            bb_rec = 1e9;
            a.gap_bits = gap; a.tx_left = n; settle;
            read16(8'h82, f1);
            bb_sent = a.n_ok + a.n_txfail; bb_seen = f1 - f0;
        end
    endtask

    // ---- switching from SPI to CAN with traffic on the bus -------------------
    integer sw_early, sw_err;                       // windows / errors before the final reg0=1
    task switch_spi_to_can(input correct, input integer target);
        begin
            fresh; arm_spi;
            a.gap_bits = 10; a.tx_left = 1000; #(CAN_BIT_NS*150);
            #($urandom(seed) % 250_000);
            force_cnt = 0; a.clear_results; b.clear_results;
            if (correct) reg_write(8'd0, 8'd0);
            reg_write(8'd4, 8'd2);
            reg_write(8'd1, target[7:0]); reg_write(8'd2, target[15:8]); reg_write(8'd3, 8'd1);
            sw_early = force_cnt; sw_err = a.n_txfail + a.n_arb;
            fork
                reg_write(8'd0, 8'd1);
                if (correct) begin if (!led_arm) @(posedge led_arm); sw_early = force_cnt; sw_err = a.n_txfail + a.n_arb; end
            join
            // the frame on the wire now, then two whole ones
            a.clear_results; b.clear_results; #(CAN_BIT_NS*330);
            a.tx_left = (a.state == 2) ? 1 : 0; settle;
        end
    endtask

    // ---- tests ---------------------------------------------------------------
    integer i, j, n, t, w, ok, worst, frames; real x, y, z; reg [14:0] c; reg [71:0] s9;
    reg [15:0] v0, v1;
    integer wl [0:3];
    integer pick [0:31]; integer npick;

    task find_bits;                                 // representative wire bits, from the frame itself
        integer q; reg [31:0] got; begin
            npick = 0; got = 0;
            for (q = 0; q <= i_last; q = q + 1) begin
                if ((q == 0) ||
                    (!got[0] && wfld[q] == FL_ID && wbit[q]) ||
                    (!got[1] && wfld[q] == FL_ID && !wbit[q]) ||
                    (wfld[q] == FL_ID && wbit[q] && wfld[q+1] == FL_RTR) ||
                    (wfld[q] == FL_RTR) ||
                    (!got[2] && wfld[q] == FL_CTRL && wbit[q]) ||
                    (!got[3] && wfld[q] == FL_DATA && wbit[q]) ||
                    (!got[4] && wfld[q] == FL_DATA && !wbit[q]) ||
                    (!got[5] && wstf[q] && wbit[q]) || (!got[6] && wstf[q] && !wbit[q]) ||
                    (!got[7] && wfld[q] == FL_CRC && wbit[q]) ||
                    (q == i_crcdel - 1) || (q >= i_crcdel && q <= i_eof1) || (q >= i_last - 1)) begin
                    pick[npick] = q; npick = npick + 1;
                end
                if (wfld[q] == FL_ID)   begin if (wbit[q]) got[0] = 1; else got[1] = 1; end
                if (wfld[q] == FL_CTRL && wbit[q]) got[2] = 1;
                if (wfld[q] == FL_DATA) begin if (wbit[q]) got[3] = 1; else got[4] = 1; end
                if (wstf[q])            begin if (wbit[q]) got[5] = 1; else got[6] = 1; end
                if (wfld[q] == FL_CRC && wbit[q]) got[7] = 1;
            end
        end
    endtask

    initial begin
        wl[0] = 1; wl[1] = 2; wl[2] = 6; wl[3] = 8;
        if ($test$plusargs("VCD")) begin
            $dumpfile("tb_can_campaign.vcd"); $dumpvars(1, tb_can_campaign); $dumpvars(1, a); $dumpvars(1, b);
        end
        detail = $test$plusargs("DETAIL");
        if ($value$plusargs("SEED=%d", i));   else i = 1;    seed = i;
        if ($value$plusargs("PPM_A=%f", x)) a.err_ppm = x;
        if ($value$plusargs("PPM_B=%f", x)) b.err_ppm = x;
        if ($value$plusargs("PPM_F=%f", x)) f_ppm = x;
        if ($value$plusargs("TEC=%d", i)) tec_start = i;
        if ($value$plusargs("DLY=%f", x)) begin t_drv = x/2.0; t_rcv = x/2.0; end
        a.tx_sync_rec = $test$plusargs("TXSYNC"); b.tx_sync_rec = a.tx_sync_rec;
        a.tx_id = ID; a.tx_dlc = DLC; a.tx_data = DATA;
        b.tx_id = 11'h2AA; b.tx_dlc = 4'd8; b.tx_data = 64'h0123456789ABCDEF;
        build_frame;
        #200_000;                                   // FPGA power-on reset, nodes join the bus

        if ($test$plusargs("SWEEP"))     do_sweep;
        else if ($test$plusargs("MEAS")) do_meas;
        else                             do_default;

        if (errors == 0) $display("ALL TESTS PASSED");
        else             $display("%0d TEST(S) FAILED", errors);
        $finish;
    end

    task do_sweep;
        begin
            for (i = 0; i <= i_last; i = i + 1)
                $display("WIRE,%0d,%0s%0s,%0d", i, fldname(wfld[i]), wstf[i] ? "/stuff" : "", wbit[i]);
            for (j = 0; j < 4; j = j + 1)
                for (t = 0; t <= i_last; t = t + 1) run_case(t, wl[j]);
            run_case(35, 4);                // CAN-same-value in host/campaigns/can.json
            $display("  %0d cases, %0d differ from the bit-string prediction", n_case, n_bad);
            check(n_bad == 0, "sweep: every case matches the bit-string prediction, one injection each");
        end
    endtask

    task do_default;
        begin
            // ===== the model itself =====
            s9 = "123456789"; c = 15'd0;
            for (i = 71; i >= 0; i = i - 1) c = a.crc_step(c, s9[i]);
            check(c === 15'h059E, "CRC: node gives 0x059E, the published CRC-15/CAN check value");

            fresh; b.on = 1'b1; #(CAN_BIT_NS*14); force_cnt = 0;
            fork one_frame; capture; join
            judge;
            $display("CASE,none,0,%0s,%0s,%0d", txname(r_tx), rxname(r_rx), force_cnt);
            check(r_tx == 1 && r_rx == 1, "clean frame, injector off: sent, acknowledged, right data");
            check(force_cnt == 0 && a.n_err == 0 && b.n_err == 0 && a.tec == 0 && b.rec == 0,
                  "clean frame: no forced bit, no error, TEC and REC stay 0");
            check(a.crc === ref_crc && b.crc_rx === ref_crc,
                  "CRC: nodes A and B agree with long division of the frame");
            ok = 1;
            for (i = 0; i < nwire; i = i + 1)
                if (cap[i] !== ((i == i_ack) ? 1'b0 : wbit[i])) begin
                    ok = 0; $display("  wire bit %0d is %b", i, cap[i]);
                end
            $display("  frame: %0d bits on the wire, CRC 0x%04X", nwire, ref_crc);
            check(ok, "clean frame: every bit on the bus is the one built without the model");

            x = a.err_ppm; y = b.err_ppm; ok = 1;
            for (i = 0; i < 2; i = i + 1) begin
                a.err_ppm = i ? 2500.0 : -2500.0; b.err_ppm = -a.err_ppm;
                fresh; #(CAN_BIT_NS*14); one_frame; judge;
                if (r_tx != 1 || r_rx != 1) ok = 0;
            end
            a.err_ppm = x; b.err_ppm = y;
            check(ok, "resync: node clocks 0.5 % apart, both ways, clean frame accepted");

            fresh; b.on = 1'b0; #(CAN_BIT_NS*14); one_frame;
            check(a.tx_res == 8 && a.err_idx == i_ack && a.tec == 8,
                  "node B absent: A reports an ACK error in the ACK slot");
            x = a_low / CAN_BIT_NS;
            check(x > 5.99 && x < 6.01, "error flag: 6 dominant bits");
            b.on = 1'b1;
            fresh; a.rx_stuck = 1'b1; #(CAN_BIT_NS*14); one_frame;
            check(a.tx_res == 4 && a.err_idx == 0,
                  "A's RXD stuck recessive: A reports bit_dom, on SOF");
            check(a.tec == 128 && a.n_err == 16,
                  "A's RXD stuck recessive: every flag bit is one more error, error-passive at once");
            a.rx_stuck = 1'b0;

            fresh; #(CAN_BIT_NS*14); b.rx_flip = i_crcdel - 20; one_frame; b.rx_flip = -1;
            check(b.rx_res == 7 && a.tx_res == 8,
                  "only B reads one bit wrong: B reports crc and does not ACK, A reports ack");
            fresh; b.phase_add = 0; #(CAN_BIT_NS*14); b.tx_left = 1; a.tx_left = 1; settle;
            check(a.tx_res == 2 && b.tx_res == 1 && a.rx_res == 1 && a.rx_id === 11'h2AA &&
                  a.rx_data === 64'h0123456789ABCDEF && a.n_err == 0 && b.n_err == 0,
                  "both send: the lower ID wins, the loser receives the frame without an error");
            fresh; #(CAN_BIT_NS*14); a.oneshot = 1'b0; b.on = 1'b0; a.tx_left = 1;
            #(CAN_BIT_NS*400); b.reinit; b.on = 1'b1; settle; a.oneshot = 1'b1;
            check(a.n_ok == 1 && a.n_txfail >= 2 && b.n_rx == 1,
                  "single-shot off: A repeats until B is there, then once is enough");

            // ===== representative cases =====
            find_bits;
            for (i = 0; i < npick; i = i + 1) run_case(pick[i], 1);
            for (i = 0; i < npick; i = i + 4) begin run_case(pick[i], 2); run_case(pick[i], 6); end
            for (i = 1; i < npick; i = i + 6) run_case(pick[i], 8);
            run_case(35, 4);                // CAN-same-value in host/campaigns/can.json
            $display("  %0d cases, %0d differ from the bit-string prediction", n_case, n_bad);
            check(n_bad == 0, "cases: tx, rx and count match the bit-string prediction");

            // ===== ideal clocks are not needed =====
            n = n_bad; x = a.err_ppm; y = f_ppm; z = b.err_ppm;
            a.err_ppm = 100.0; b.err_ppm = -100.0; f_ppm = -100.0;
            run_case(i_last - 1, 1); run_case(i_last, 1);
            a.err_ppm = -100.0; b.err_ppm = 100.0; f_ppm = 100.0;
            run_case(i_last - 1, 1); run_case(i_last, 1);
            check(n_bad == n, "clock errors of 100 ppm, both ways: late bits still hit");
            a.err_ppm = x; b.err_ppm = z; f_ppm = y;

            // ===== window timing =====
            worst = 1; y = t_drv; z = t_rcv;
            for (i = 0; i < 3; i = i + 1) begin
                x = (i == 0) ? 10.0 : (i == 1) ? 105.0 : 175.0; t_drv = x/2.0; t_rcv = x/2.0;
                measure(i_last, 1, 10);
                $display("  delay %0.0f ns: window %0.0f..%0.0f ns late at A; from sample point to window edge at least %0.0f (A), %0.0f (B) ns",
                         x, ls_min, ls_max, rmin(rmin(ms_a, me_a), mn_a), rmin(rmin(ms_b, me_b), mn_b));
                if (ms_a < 300.0 || me_a < 300.0 || mn_a < 300.0 ||
                    ms_b < 300.0 || me_b < 300.0 || mn_b < 300.0) worst = 0;
            end
            t_drv = y; t_rcv = z;
            check(worst, "window, last EOF bit: edges at least 300 ns from every sample point");

            // ===== switching protocol while CAN frames run =====
            ok = 1; n = 0;
            for (i = 0; i < 4; i = i + 1) begin
                switch_spi_to_can(1'b1, i_ackdel);
                if (sw_early != 0 || sw_err != 0) ok = 0;
                predict(i_ackdel, 1);
                if (a.tx_res != p_tx || a.n_txfail < 1) n = n + 1;
            end
            check(ok, "SPI to CAN, reg0=0 first: nothing forced before the final reg0=1");
            check(n == 0, "SPI to CAN, reg0=0 first: the new fault is live afterwards");
            switch_spi_to_can(1'b0, i_ackdel);
            $display("  reg4=2 first: %0d forced windows, %0d frames lost before the final reg0=1",
                     sw_early, sw_err);
            check(sw_early > 0 && sw_err > 0, "SPI to CAN, reg4=2 first while armed: frames are corrupted");

            // ===== frames close together =====
            arm_can(16'd0, 8'd0);                   // CAN selected, nothing forced
            back_to_back(4, 0);
            $display("INFO: 3-bit intermission: %0d frames sent, FPGA counted %0d, bus recessive for %0.2f bits",
                     bb_sent, bb_seen, bb_rec / CAN_BIT_NS);
            back_to_back(4, 1);
            check(bb_sent == 4 && bb_seen == 4, "one idle bit after the intermission: FPGA counts every frame");
        end
    endtask

    // ---- +MEAS ---------------------------------------------------------------
    real errs [0:15];
    task do_meas;
        begin
            // (a) window against node A's bit boundary
            for (i = 0; i < 4; i = i + 1) begin
                x = (i == 0) ? 10.0 : (i == 1) ? 70.0 : (i == 2) ? 105.0 : 175.0;
                t_drv = x/2.0; t_rcv = x/2.0;
                for (j = 0; j < 2; j = j + 1) begin
                    t = j ? i_last : 2; w = 1; measure(t, w, 48);
                    $display("TIMING,delay=%0.0f,bit=%0d,start_late=%0.0f..%0.0f,end_late=%0.0f..%0.0f,A:start_to_sample=%0.0f,sample_to_end=%0.0f,end_to_next=%0.0f,B:%0.0f,%0.0f,%0.0f",
                             x, t, ls_min, ls_max, le_min, le_max, ms_a, me_a, mn_a, ms_b, me_b, mn_b);
                end
            end

            // (b) FPGA clock error: which bits of A read the forced level
            errs[0] = 100; errs[1] = -100; errs[2] = 1000; errs[3] = -1000; errs[4] = 2500; errs[5] = -2500;
            errs[6] = 5000; errs[7] = -5000; errs[8] = 10000; errs[9] = -10000;
            for (n = 0; n < 2; n = n + 1) begin
                x = n ? 175.0 : 105.0; t_drv = x/2.0; t_rcv = x/2.0;
                for (j = 0; j < 10; j = j + 1) begin
                    f_ppm = errs[j]; arm_can(16'd0, 8'd1); worst = -1; ok = 0; frames = 0;
                    for (t = 0; t <= i_last; t = t + 1) begin
                        reg_write(8'd1, t[7:0]); fresh; #(CAN_BIT_NS*14); one_frame; hits;
                        if (h_first != t || h_num != 1) begin
                            if (worst < 0) worst = t;
                            if (h_num > 0 && frames == 0) begin frames = t; ok = h_first; end
                        end
                    end
                    if (worst < 0) $display("CLOCK,delay=%0.0f,fpga_ppm=%0.0f,all %0d bits hit right", x, errs[j], i_last+1);
                    else $display("CLOCK,delay=%0.0f,fpga_ppm=%0.0f,first target not hit=%0d,first other bit hit: target %0d hit %0d",
                                  x, errs[j], worst, frames, ok);
                end
                // the clock error at which the last EOF bit is missed
                arm_can(i_last[15:0], 8'd1);
                for (j = -1; j <= 1; j = j + 2) begin
                    y = 0;
                    for (i = 20; i <= 100 && y == 0; i = i + 1) begin
                        f_ppm = j * i * 100.0; ok = 1;
                        for (frames = 0; frames < 12; frames = frames + 1) begin
                            fresh; a.phase_add = frames * 7.1; #(CAN_BIT_NS*14); one_frame; hits;
                            if (h_first != i_last || h_num != 1) ok = 0;
                        end
                        if (!ok) y = f_ppm;
                    end
                    $display("CLOCK,delay=%0.0f,last EOF bit first missed at %0.2f %%", x, y/10000.0);
                end
            end
            f_ppm = 0; t_drv = 52.5; t_rcv = 52.5;

            // (c) frames close together
            for (n = 0; n < 3; n = n + 1) begin
                x = (n == 0) ? 10.0 : (n == 1) ? 105.0 : 175.0; t_drv = x/2.0; t_rcv = x/2.0;
                for (j = 1; j < 3; j = j + 1) begin
                    f_ppm = (j == 1) ? 100.0 : -100.0; a.err_ppm = -f_ppm;
                    arm_can(16'd0, 8'd0);
                    for (w = 0; w < 2; w = w + 1) begin
                        ok = 0; frames = 0; y = 1e9; bb_max = 0;
                        for (i = 0; i < (w ? 5 : 40); i = i + 1) begin
                            back_to_back(5, w); ok = ok + bb_seen; frames = frames + bb_sent;
                            y = rmin(y, bb_rec);
                        end
                        $display("B2B,delay=%0.0f,fpga_ppm=%0.0f,a_ppm=%0.0f,idle_bits=3+%0d,sent=%0d,counted=%0d,recessive=%0.1f..%0.1f FPGA clocks (needs 265)",
                                 x, f_ppm, a.err_ppm, w, frames, ok, y / CLK_NS, bb_max / CLK_NS);
                    end
                end
            end
            f_ppm = 0; a.err_ppm = 0; t_drv = 52.5; t_rcv = 52.5;
            // a frame that was not seen as new: the bit count of the frame before goes on
            arm_can(i_last[15:0] + 16'd30, 8'd1); a.reinit; b.reinit; #(CAN_BIT_NS*14);
            read16(8'h80, v0); a.gap_bits = 0; a.tx_left = 2; settle; read16(8'h80, v1);
            $display("B2B,target=%0d (past the end),two frames,windows=%0d,ok=%0d,arb=%0d,failed=%0d",
                     i_last + 30, v1 - v0, a.n_ok, a.n_arb, a.n_txfail);

            // automatic retransmission
            for (i = 0; i < i_last && !(wfld[i] == FL_DATA && wbit[i] && !wstf[i]); i = i + 1) ;
            arm_can(i[15:0], 8'd1); wl[0] = 0; wl[1] = 0; wl[2] = 0; wl[3] = 0;
            for (j = 0; j < 40; j = j + 1) begin
                fresh; a.oneshot = 1'b0; #(CAN_BIT_NS*14); a.tx_left = 1; settle; a.oneshot = 1'b1;
                n = (a.n_txfail > 3) ? 3 : a.n_txfail; wl[n] = wl[n] + 1;
            end
            $display("RETRY,bit=%0d,single-shot off,40 frames: %0d went through after 1 fault, %0d after 2, %0d after 3 or more",
                     i, wl[1], wl[2], wl[3]);

            // armed while a frame is on the wire and the bit count is already past the target
            ok = 0; frames = 0; y = 1e9; arm_can(16'd0, 8'd0);
            for (j = 0; j < 20; j = j + 1) begin
                fresh; reg_write(8'd0, 8'd0); reg_write(8'd3, 8'd70);
                a.gap_bits = 10; a.tx_left = 1000; #($urandom(seed) % 400_000);
                fork reg_write(8'd0, 8'd1); begin @(posedge f_seen); #1; end join
                x = t_fe - t_fs; if (x < 70*CAN_BIT_NS - 10.0) ok = ok + 1;
                y = rmin(y, x); a.tx_left = 0; settle;
            end
            $display("LATEARM,armed at a random moment, target=0,width=70: %0d of 20 first windows cut short, shortest %0.2f bits",
                     ok, y / CAN_BIT_NS);

            // nobody acknowledges and A keeps trying
            reg_write(8'd0, 8'd0); fresh; b.on = 1'b0; a.oneshot = 1'b0; #(CAN_BIT_NS*14); a.tx_left = 1;
            #(CAN_BIT_NS*4000);
            $display("ABSENT,B off,single-shot off: %0d attempts in 8 ms,first error=%0s,a_tec=%0d,bus-off=%0d",
                     a.n_txfail, txname(a.tx_res), a.tec, a.state == 8);
            a.oneshot = 1'b1; b.on = 1'b1;

            // the same fault again and again, error counters kept
            arm_can(i[15:0], 8'd1);
            fresh; #(CAN_BIT_NS*14);
            for (j = 1; j <= 40; j = j + 1) begin
                a.tx_res = 0; b.rx_res = 0; ok = a.tec; one_frame;
                if (j <= 2 || (ok < 128 && a.tec >= 128) || (a.tec >= 256 && ok < 256) || j == 17 || j == 40)
                    $display("REPEAT,fault %0d,a=%0s,b=%0s,a_tec=%0d,b_rec=%0d%0s", j, txname(a.tx_res),
                             rxname(b.rx_res), a.tec, b.rec, a.state == 8 ? ",A is bus-off" : "");
                if (a.state == 8) j = 41;
            end
        end
    endtask

    initial begin
        #400_000_000.0;
        if ($test$plusargs("SWEEP") || $test$plusargs("MEAS")) #10_000_000_000.0;
        $display("FAIL: TIMEOUT"); $finish;
    end
endmodule
