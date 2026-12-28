`timescale 1ns / 1ps
//
// hardfuzz_v1_top.v — top level for the HardFuzz v1 board (rev B), iCE40HX4K-TQ144.
//
// Port names match constraints/hardfuzz_v1.pcf, which is generated from the schematic.
// This file owns what is specific to the board: pads, power-on reset, the two host
// UARTs and the idle levels of unused outputs. The injectors and the register map are in
// multi_inject_core.v (reg4: 0 = SPI, 1 = I2C, 2 = CAN).
//
// SPI MISO: buffer U16 has no off state. While spi_miso_oe is 0 it drives the spi_miso
// pin towards the FPGA, so that pin must be hi-Z whenever spi_miso_oe is 0.
//
// Host UARTs: the ESP32 (host_*) and the FT2232 (ft_uart_*) share one register port.
// Both hear every reply. Only one of them may send at a time.
//
// Tri-states are inferred (yosys maps them to SB_IO), so this also runs in Icarus.
//
module hardfuzz_v1_top #(
    parameter integer CLK_HZ      = 12_000_000,
    parameter integer BAUD        = 115_200,
    parameter [6:0]   I2C_ADDR    = 7'h42,
    parameter integer CAN_BITRATE = 500_000,
    parameter integer POR_BITS    = 10            // reset for 2^10 clocks = 85 us
) (
    input  wire clk12,
    // host UARTs, named from the host's side: *_txd / *_tx come in, *_rxd / *_rx go out
    input  wire host_txd,       // ESP32
    output wire host_rxd,
    input  wire ft_uart_tx,     // FT2232 channel B
    output wire ft_uart_rx,
    // SPI, facing the target MCU (the FPGA is the slave)
    input  wire spi_sclk,
    input  wire spi_cs,         // active low
    input  wire spi_mosi,
    output wire spi_miso,
    output wire spi_miso_oe,    // direction of U16: 1 = FPGA drives the target's MISO
    // SPI, facing the target's peripheral (inline mode, not implemented)
    output wire spio_sclk,
    output wire spio_cs,
    output wire spio_mosi,
    input  wire spio_miso,
    // I2C tap, open-drain
    inout  wire i2c_scl,
    inout  wire i2c_sda,
    // CAN transceiver, logic side
    input  wire can_rxd,
    output wire can_txd,
    // target UART taps (inline mode, not implemented)
    input  wire uart_trx,
    output wire uart_ttx,
    input  wire uart2_rx,
    output wire uart2_tx,
    // trigger
    input  wire trig_in,        // not used yet
    output wire trig_out,
    // LEDs, active high
    output wire led_hb,
    output wire led_arm
);
    // ---- power-on reset -----------------------------------------------------
    // No button reaches an I/O pin. The iCE40 loads these initial values with the
    // bitstream, so the counter starts at 0 at power-up and after SW1 (CRESET).
    reg [POR_BITS-1:0] por_cnt = {POR_BITS{1'b0}};
    reg                rst     = 1'b1;
    always @(posedge clk12) begin
        if (!(&por_cnt)) por_cnt <= por_cnt + 1'b1;
        rst <= ~&por_cnt;
    end

    // ---- injectors ----------------------------------------------------------
    wire uart_tx, miso_bit, sel_spi, scl_oe, sda_oe, can_force, trig;

    multi_inject_core #(
        .CLK_HZ(CLK_HZ), .BAUD(BAUD), .I2C_ADDR(I2C_ADDR),
        .WITH_CAN(1), .CAN_BITRATE(CAN_BITRATE)
    ) u_core (
        .clk(clk12), .rst(rst),
        .uart_rx_i(host_txd & ft_uart_tx),        // both idle high
        .uart_tx_o(uart_tx),
        .spi_sclk(spi_sclk), .spi_cs_n(spi_cs), .spi_mosi(spi_mosi),
        .spi_miso_bit(miso_bit), .sel_spi(sel_spi),
        .i2c_scl_i(i2c_scl), .i2c_sda_i(i2c_sda),
        .i2c_scl_oe(scl_oe), .i2c_sda_oe(sda_oe),
        .can_rxd(can_rxd), .can_force(can_force),
        .trig(trig), .armed(led_arm), .heartbeat(led_hb));

    // ---- pads: everything stays at its idle level while in reset ------------
    assign host_rxd    = uart_tx | rst;
    assign ft_uart_rx  = uart_tx | rst;

    assign spi_miso_oe = sel_spi & ~spi_cs & ~rst;
    assign spi_miso    = spi_miso_oe ? miso_bit : 1'bz;

    assign i2c_scl     = (scl_oe & ~rst) ? 1'b0 : 1'bz;
    assign i2c_sda     = (sda_oe & ~rst) ? 1'b0 : 1'bz;

    // can_force and trig come out of comparators, which glitch for some ns while a counter
    // carries. Register them so no glitch reaches the CAN bus or a trigger input. This adds
    // one clock (83 ns). Both registers power up at 0, the idle state.
    reg can_dom = 1'b0, trig_q = 1'b0;
    always @(posedge clk12) begin
        can_dom <= can_force & ~rst;
        trig_q  <= trig & ~rst;
    end
    assign can_txd     = ~can_dom;                 // 0 = dominant
    assign trig_out    = trig_q;

    // ---- unused outputs, at their idle level --------------------------------
    assign spio_cs     = 1'b1;
    assign spio_sclk   = 1'b0;
    assign spio_mosi   = 1'b0;
    assign uart_ttx    = 1'b1;
    assign uart2_tx    = 1'b1;
endmodule
