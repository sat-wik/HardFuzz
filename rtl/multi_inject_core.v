`timescale 1ns / 1ps
//
// multi_inject_core.v — the combined injector, without any board pins.
//
// One `ctrl_regs` drives the SPI bit-flip, I2C clock-stretch and (optional) CAN frame
// corruption injectors; reg4 selects which protocol is live. Only the selected protocol
// can drive its bus. Used by two tops that own the pins, tri-states and reset source:
//   multi_inject_top.v  Cmod A7 (SPI + I2C, WITH_CAN = 0)
//   hardfuzz_v1_top.v   HardFuzz v1 board, iCE40HX4K (SPI + I2C + CAN)
//
// Bus outputs are split into value + enable so that the top can build the pad:
//   MISO: drive `spi_miso_bit` only while `sel_spi` and CS are both active
//   I2C : open-drain, pull the line low while `*_oe` is 1, else release it
//   CAN : drive TXD low (dominant) while `can_force` is 1, else high
//
// Register map (write 'W' addr data; read 'R' addr):
//   reg0  control : bit0 enable, bit1 clr
//   reg1..reg3    : protocol params —
//                     SPI: reg1/2 = frame,  reg3 = bit
//                     I2C: reg1 = byte,     reg2/3 = stretch_len
//                     CAN: reg1/2 = bit,    reg3 = width
//   reg4  protocol: 0 = SPI, 1 = I2C, 2 = CAN (only with WITH_CAN = 1)
//   status 0x80..0x83 = the active protocol's counters (matches the standalone tops):
//     SPI: frame_idx lo/hi, flip_count     I2C: byte_index, stretch_count lo/hi
//     CAN: corrupt_count lo/hi, frame_count lo/hi
//
module multi_inject_core #(
    parameter integer CLK_HZ      = 12_000_000,
    parameter integer BAUD        = 115_200,
    parameter [6:0]   I2C_ADDR    = 7'h42,
    parameter integer WITH_CAN    = 0,
    parameter integer CAN_BITRATE = 500_000
) (
    input  wire        clk,
    input  wire        rst,           // active high, synchronous
    // host UART
    input  wire        uart_rx_i,
    output wire        uart_tx_o,
    // SPI slave
    input  wire        spi_sclk,
    input  wire        spi_cs_n,
    input  wire        spi_mosi,
    output wire        spi_miso_bit,  // MISO value, after injection
    output wire        sel_spi,       // 1 = SPI is the live protocol
    // I2C slave (open-drain: 1 = pull low)
    input  wire        i2c_scl_i,
    input  wire        i2c_sda_i,
    output wire        i2c_scl_oe,
    output wire        i2c_sda_oe,
    // CAN transceiver, logic side
    input  wire        can_rxd,
    output wire        can_force,     // 1 = force the bus dominant
    // status
    output wire        trig,          // high while a fault is being injected
    output wire        armed,         // reg0 enable
    output wire        heartbeat      // 1 Hz square wave
);
    localparam integer CLKS_PER_BIT = CLK_HZ / BAUD;
    localparam integer NREGS = 8;

    // ---- host UART + control registers --------------------------------------
    wire       rx_valid; wire [7:0] rx_data;
    wire       tx_busy;  wire       tx_start; wire [7:0] tx_data;
    uart_rx #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_rx (
        .clk(clk), .rst(rst), .rx(uart_rx_i), .valid(rx_valid), .data(rx_data));
    uart_tx #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_tx (
        .clk(clk), .rst(rst), .start(tx_start), .data(tx_data),
        .tx(uart_tx_o), .busy(tx_busy));

    wire [8*NREGS-1:0] regs_flat;
    wire        wr_stb; wire [7:0] wr_addr, wr_data;
    reg  [8*8-1:0] status_flat;
    ctrl_regs #(.NREGS(NREGS)) u_regs (
        .clk(clk), .rst(rst),
        .rx_valid(rx_valid), .rx_data(rx_data),
        .tx_busy(tx_busy), .tx_start(tx_start), .tx_data(tx_data),
        .regs_flat(regs_flat),
        .wr_stb(wr_stb), .wr_addr(wr_addr), .wr_data(wr_data),
        .status_flat(status_flat));

    wire [1:0]  protocol = regs_flat[8*4 +: 2];      // 0 = SPI, 1 = I2C, 2 = CAN
    wire        enable   = regs_flat[8*0 + 0];
    wire        clr      = wr_stb & (wr_addr == 8'd0) & wr_data[1];
    wire        sel_i2c  = (protocol == 2'd1);
    wire        sel_can  = (protocol == 2'd2) && (WITH_CAN != 0);
    assign      sel_spi  = (protocol == 2'd0);

    // ---- SPI injector -------------------------------------------------------
    wire        miso_clean, spi_flip, spi_bit_taken;
    wire [2:0]  spi_bit_num;
    wire [15:0] spi_frame_idx;
    wire [15:0] spi_target_frame = {regs_flat[8*2 +: 8], regs_flat[8*1 +: 8]};
    wire [2:0]  spi_target_bit   = regs_flat[8*3 +: 3];

    spi_slave u_spi (
        .clk(clk), .rst(rst),
        .sclk(spi_sclk), .cs_n(spi_cs_n), .mosi(spi_mosi),
        .miso_bit(miso_clean), .rx_data(), .rx_valid(),
        .frame_idx(spi_frame_idx), .bit_num(spi_bit_num), .bit_taken(spi_bit_taken),
        .clr_frame(clr & sel_spi));
    bitflip_inj u_bf (
        .enable(enable & sel_spi),
        .target_frame(spi_target_frame), .target_bit(spi_target_bit),
        .frame_idx(spi_frame_idx), .bit_num(spi_bit_num),
        .line_in(miso_clean), .line_out(spi_miso_bit), .flip_active(spi_flip));

    // ---- I2C injector -------------------------------------------------------
    wire        scl_oe, sda_oe, do_stretch, i2c_stretching;
    wire [15:0] dist_len;
    wire [7:0]  i2c_byte_index;
    wire [7:0]  i2c_target_byte  = regs_flat[8*1 +: 8];
    wire [15:0] i2c_stretch_len  = {regs_flat[8*3 +: 8], regs_flat[8*2 +: 8]};

    // drive the open-drain bus only in I2C mode
    assign i2c_scl_oe = sel_i2c & scl_oe;
    assign i2c_sda_oe = sel_i2c & sda_oe;

    i2c_slave #(.ADDR(I2C_ADDR)) u_i2c (
        .clk(clk), .rst(rst),
        .scl_i(i2c_scl_i), .sda_i(i2c_sda_i),
        .scl_oe(scl_oe), .sda_oe(sda_oe),
        .do_stretch(do_stretch), .stretch_len(dist_len),
        .byte_index(i2c_byte_index), .rx_data(), .rx_valid(),
        .stretching(i2c_stretching));
    timing_distort u_td (
        .enable(enable & sel_i2c),
        .target_byte(i2c_target_byte), .stretch_len_in(i2c_stretch_len),
        .byte_index(i2c_byte_index),
        .do_stretch(do_stretch), .stretch_len_out(dist_len));

    // ---- CAN injector (optional) --------------------------------------------
    wire [15:0] can_frame_count, can_corrupt_count;
    wire [15:0] can_target_bit = {regs_flat[8*2 +: 8], regs_flat[8*1 +: 8]};
    wire [7:0]  can_width      = regs_flat[8*3 +: 8];
    generate
        if (WITH_CAN != 0) begin : g_can
            frame_corrupt #(.CLK_HZ(CLK_HZ), .CAN_BITRATE(CAN_BITRATE)) u_can (
                .clk(clk), .rst(rst),
                .can_rx(can_rxd), .force_dominant(can_force),
                .enable(enable & sel_can),
                .target_bit(can_target_bit), .width(can_width), .clr(clr),
                .frame_count(can_frame_count), .corrupt_count(can_corrupt_count));
        end else begin : g_no_can
            assign can_force         = 1'b0;
            assign can_frame_count   = 16'd0;
            assign can_corrupt_count = 16'd0;
        end
    endgenerate

    assign trig  = spi_flip | i2c_stretching | can_force;
    assign armed = enable;

    // ---- counters (per protocol) --------------------------------------------
    // flip_count counts flipped bits that the master clocked in. The level on MISO alone is not
    // enough: it also changes after the last clock of a transfer, where nobody reads it.
    reg [7:0]  flip_count = 8'd0;
    reg [15:0] stretch_count = 16'd0; reg str_d = 1'b0;
    always @(posedge clk) begin
        if (rst || clr) begin
            flip_count <= 8'd0; stretch_count <= 16'd0; str_d <= 1'b0;
        end else begin
            if (spi_flip & spi_bit_taken) flip_count <= flip_count + 8'd1;
            str_d <= i2c_stretching;
            if (i2c_stretching & ~str_d) stretch_count <= stretch_count + 16'd1;
        end
    end

    always @(*) begin
        status_flat = 64'd0;
        if (sel_i2c) begin
            status_flat[8*0 +: 8] = i2c_byte_index;
            status_flat[8*1 +: 8] = stretch_count[7:0];
            status_flat[8*2 +: 8] = stretch_count[15:8];
        end else if (sel_can) begin
            status_flat[8*0 +: 8] = can_corrupt_count[7:0];
            status_flat[8*1 +: 8] = can_corrupt_count[15:8];
            status_flat[8*2 +: 8] = can_frame_count[7:0];
            status_flat[8*3 +: 8] = can_frame_count[15:8];
        end else begin
            status_flat[8*0 +: 8] = spi_frame_idx[7:0];
            status_flat[8*1 +: 8] = spi_frame_idx[15:8];
            status_flat[8*2 +: 8] = flip_count;
        end
    end

    // ---- heartbeat ----------------------------------------------------------
    reg [$clog2(CLK_HZ/2)-1:0] hb_cnt = 0;
    reg hb = 1'b0;
    always @(posedge clk) begin
        if (hb_cnt == (CLK_HZ/2)-1) begin hb_cnt <= 0; hb <= ~hb; end
        else hb_cnt <= hb_cnt + 1'b1;
    end
    assign heartbeat = hb;
endmodule
