`timescale 1ns / 1ps
//
// multi_inject_top.v — combined SPI + I2C injector in one bitstream (Month 4 polish).
//
// One `ctrl_regs` drives both the SPI bit-flip and I2C clock-stretch injectors; reg4
// selects which protocol is live, so you switch protocols by re-arming over UART
// instead of reflashing the FPGA. Only the selected protocol drives its bus; the other
// is held idle (SPI MISO tri-stated, I2C lines released), so both can stay wired at once.
//
// This is the Cmod A7 wrapper: pins, tri-states and the button reset. The logic is in
// multi_inject_core.v, which hardfuzz_v1_top.v (the custom board) shares.
//
// CAN is left out of this build for pin budget (Pmod JA holds SPI's 4 + I2C's 2 + trig);
// use can_inject_top, or hardfuzz_v1_top on the custom board, which has all three.
//
// Register map (write 'W' addr data; read 'R' addr):
//   reg0  control : bit0 enable, bit1 clr
//   reg1..reg3    : protocol params —
//                     SPI: reg1/2 = frame,  reg3 = bit
//                     I2C: reg1 = byte,     reg2/3 = stretch_len
//   reg4  protocol: 0 = SPI, 1 = I2C
//   status 0x80..0x82 = the active protocol's counters (matches the standalone tops):
//     SPI: frame_idx lo/hi, flip_count     I2C: byte_index, stretch_count lo/hi
//
module multi_inject_top #(
    parameter integer CLK_HZ   = 12_000_000,
    parameter integer BAUD     = 115_200,
    parameter [6:0]   I2C_ADDR = 7'h42
) (
    input  wire        sysclk,
    input  wire [1:0]  btn,
    output wire [1:0]  led,
    // host UART
    output wire        uart_rxd_out,
    input  wire        uart_txd_in,
    // SPI slave (to STM32 master)
    input  wire        spi_sclk,
    input  wire        spi_cs_n,
    input  wire        spi_mosi,
    output wire        spi_miso,
    // I2C slave (open-drain)
    inout  wire        i2c_scl,
    inout  wire        i2c_sda,
    // scope/logic-analyzer trigger
    output wire        trig_out
);
    wire miso_bit, sel_spi, scl_oe, sda_oe;

    multi_inject_core #(
        .CLK_HZ(CLK_HZ), .BAUD(BAUD), .I2C_ADDR(I2C_ADDR), .WITH_CAN(0)
    ) u_core (
        .clk(sysclk), .rst(btn[0]),
        .uart_rx_i(uart_txd_in), .uart_tx_o(uart_rxd_out),
        .spi_sclk(spi_sclk), .spi_cs_n(spi_cs_n), .spi_mosi(spi_mosi),
        .spi_miso_bit(miso_bit), .sel_spi(sel_spi),
        .i2c_scl_i(i2c_scl), .i2c_sda_i(i2c_sda),
        .i2c_scl_oe(scl_oe), .i2c_sda_oe(sda_oe),
        .can_rxd(1'b1), .can_force(),
        .trig(trig_out), .armed(led[1]), .heartbeat(led[0]));

    // drive MISO only in SPI mode while selected
    assign spi_miso = (sel_spi && spi_cs_n == 1'b0) ? miso_bit : 1'bz;

    // open-drain I2C
    assign i2c_scl = scl_oe ? 1'b0 : 1'bz;
    assign i2c_sda = sda_oe ? 1'b0 : 1'bz;
endmodule
