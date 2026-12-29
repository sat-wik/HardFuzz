`timescale 1ns / 1ps
//
// tb_hardfuzz_v1.v — the board top level (hardfuzz_v1_top) with its default parameters.
//
// Covers: power-on reset and idle levels, both host UART inputs and both outputs, SPI
// bit-flip, I2C clock stretch, CAN corruption, the MISO buffer handshake, both LEDs.
//
// U16 is modelled as the board has it: while spi_miso_oe is 0 it drives the spi_miso pin.
// It toggles that pin all the time, so if the FPGA drives too the net reads X and the
// monitor fails. Monitors run on every clock from time 0; the tests run on top of them.
//
// With NETLIST defined, the design under test is the yosys netlist (`make sim-ice40`). That
// run also sees glitches between LUTs, which the RTL cannot show.
//
module tb_hardfuzz_v1;
    localparam integer CLK_HZ        = 12_000_000;
    localparam integer BAUD          = 115_200;
    localparam real    CLK_PERIOD_NS = 1.0e9 / CLK_HZ;
    localparam real    BIT_NS        = 1.0e9 / BAUD;
    localparam real    SPI_HALF_NS   = 1000.0;               // 500 kHz SPI
    localparam real    SCL_HALF      = 2000.0;               // ~125 kHz I2C
    localparam real    STRETCH_THRESH = 5000.0;
    localparam integer STRETCH_CYC   = 240;                  // 20 us
    localparam real    CAN_BIT_NS    = 24 * CLK_PERIOD_NS;   // 500 kbit/s
    localparam integer NBITS         = 45;

    reg clk = 1'b0;
    always #(CLK_PERIOD_NS/2.0) clk = ~clk;

    integer errors = 0;

    // ---- board signals -------------------------------------------------------
    reg  host_txd = 1'b1, ft_uart_tx = 1'b1;
    wire host_rxd, ft_uart_rx;

    reg  spi_sclk = 1'b0, spi_cs = 1'b1, spi_mosi = 1'b0;
    wire spi_miso, spi_miso_oe;
    reg  u16_a = 1'b0;                                       // what U16 drives back
    always #211 u16_a = ~u16_a;
    assign spi_miso = (spi_miso_oe === 1'b0) ? u16_a : 1'bz;
    wire target_miso = (spi_miso_oe === 1'b1) ? spi_miso : 1'b0;   // 100k pulldown

    wire i2c_scl, i2c_sda; pullup(i2c_scl); pullup(i2c_sda);
    reg  m_scl_oe = 1'b0, m_sda_oe = 1'b0;
    assign i2c_scl = m_scl_oe ? 1'b0 : 1'bz;
    assign i2c_sda = m_sda_oe ? 1'b0 : 1'bz;

    reg  bfm_tx = 1'b1;                                      // other CAN node
    wire can_txd;
    wire can_bus = bfm_tx & can_txd;                         // wired-AND

    wire spio_sclk, spio_cs, spio_mosi, uart_ttx, uart2_tx, trig_out, led_hb, led_arm;

    // Inputs the design does not use yet are toggled: they must not matter.
    reg  noise = 1'b0;
    always #3333 noise = ~noise;

`ifdef NETLIST
    hardfuzz_v1_net dut (
`else
    hardfuzz_v1_top dut (
`endif
        .clk12(clk),
        .host_txd(host_txd), .host_rxd(host_rxd),
        .ft_uart_tx(ft_uart_tx), .ft_uart_rx(ft_uart_rx),
        .spi_sclk(spi_sclk), .spi_cs(spi_cs), .spi_mosi(spi_mosi),
        .spi_miso(spi_miso), .spi_miso_oe(spi_miso_oe),
        .spio_sclk(spio_sclk), .spio_cs(spio_cs), .spio_mosi(spio_mosi), .spio_miso(noise),
        .i2c_scl(i2c_scl), .i2c_sda(i2c_sda),
        .can_rxd(can_bus), .can_txd(can_txd),
        .uart_trx(noise), .uart_ttx(uart_ttx), .uart2_rx(noise), .uart2_tx(uart2_tx),
        .trig_in(noise), .trig_out(trig_out),
        .led_hb(led_hb), .led_arm(led_arm));

    // Second instance at a "12 kHz clock", so one heartbeat period is 12000 clocks.
    wire hb_fast;
    hardfuzz_v1_top #(.CLK_HZ(12_000), .BAUD(1_000), .CAN_BITRATE(1_000)) dut_hb (
        .clk12(clk), .host_txd(1'b1), .host_rxd(), .ft_uart_tx(1'b1), .ft_uart_rx(),
        .spi_sclk(1'b0), .spi_cs(1'b1), .spi_mosi(1'b0), .spi_miso(), .spi_miso_oe(),
        .spio_sclk(), .spio_cs(), .spio_mosi(), .spio_miso(1'b0),
        .i2c_scl(), .i2c_sda(), .can_rxd(1'b1), .can_txd(),
        .uart_trx(1'b1), .uart_ttx(), .uart2_rx(1'b1), .uart2_tx(),
        .trig_in(1'b0), .trig_out(), .led_hb(hb_fast), .led_arm());

    // ---- monitors: true at every moment, not only when a test looks ----------
    reg can_may_force = 1'b0, i2c_may_drive = 1'b0;
    integer mon_errors = 0;
    task mon_fail(input [8*40-1:0] what);
        begin
            if (mon_errors < 10) $display("FAIL: monitor at %0t: %0s", $time, what);
            mon_errors = mon_errors + 1;
        end
    endtask
    task monitors;
        begin
            if (spio_cs !== 1'b1 || uart_ttx !== 1'b1 || uart2_tx !== 1'b1)
                mon_fail("spio_cs/uart_ttx/uart2_tx not high");
            if (spio_sclk !== 1'b0 || spio_mosi !== 1'b0) mon_fail("spio_sclk/spio_mosi not low");
            if (host_rxd !== ft_uart_rx || host_rxd === 1'bx) mon_fail("host_rxd != ft_uart_rx");
            if (spi_miso_oe !== 1'b0 && spi_miso_oe !== 1'b1) mon_fail("spi_miso_oe undefined");
            if (spi_cs && spi_miso_oe !== 1'b0) mon_fail("spi_miso_oe high while CS is high");
            if (spi_miso_oe === 1'b0 && spi_miso !== u16_a) mon_fail("FPGA fights U16 on spi_miso");
            if (spi_miso_oe === 1'b1 && spi_miso !== 1'b0 && spi_miso !== 1'b1)
                mon_fail("spi_miso floats while enabled");
            if (!can_may_force && can_txd !== 1'b1) mon_fail("can_txd not recessive");
            if (!i2c_may_drive && (i2c_scl !== !m_scl_oe || i2c_sda !== !m_sda_oe))
                mon_fail("FPGA drives I2C while not selected");
            if (trig_out !== 1'b0 && trig_out !== 1'b1) mon_fail("trig_out undefined");
        end
    endtask
    initial #1 monitors;
    always @(posedge clk) #7 monitors;      // after the clock edge
    always @(negedge clk) monitors;

    // Reset as seen from outside: CS is low at power-on, so spi_miso_oe rises when it ends.
    reg in_reset = 1'b1;
    always @(posedge spi_miso_oe) in_reset = 1'b0;

    // Outputs that something reacts to must not glitch, not even for zero time. The shortest
    // legal level on them is one clock. Bit 0 is i2c_sda, bit 6 is can_txd.
    real edge_t [0:6]; integer glitches = 0;
    wire [6:0] clean_out = {can_txd, trig_out, spi_miso_oe, host_rxd, led_arm, i2c_scl, i2c_sda};
    genvar g;
    generate for (g = 0; g < 7; g = g + 1) begin : g_glitch
        initial edge_t[g] = 0;
        always @(clean_out[g]) begin
            if ($realtime > 1000 && $realtime - edge_t[g] < 40.0) begin
                if (glitches < 5) $display("  output %0d glitches at %0t", g, $time);
                glitches = glitches + 1;
            end
            edge_t[g] = $realtime;
        end
    end endgenerate

    integer trig_pulses = 0;
    always @(posedge trig_out) trig_pulses = trig_pulses + 1;
    reg oe_seen = 1'b0;
    always @(posedge spi_miso_oe) oe_seen = 1'b1;

    // ---- helpers -------------------------------------------------------------
    task check(input ok, input [8*96-1:0] what);
        begin
            if (ok === 1'b1) $display("PASS: %0s", what);
            else begin $display("FAIL: %0s", what); errors = errors + 1; end
        end
    endtask

    reg use_ft = 1'b0;                      // 0 = ESP32 line, 1 = FT2232 line
    task uart_line(input v); begin if (use_ft) ft_uart_tx = v; else host_txd = v; end endtask
    task uart_send(input [7:0] b);
        integer i; begin
            uart_line(1'b0); #(BIT_NS);
            for (i = 0; i < 8; i = i + 1) begin uart_line(b[i]); #(BIT_NS); end
            uart_line(1'b1); #(BIT_NS);
        end
    endtask
    task uart_recv(output [7:0] b);         // samples the line of the host that asked
        integer i; begin
            if (use_ft) @(negedge ft_uart_rx); else @(negedge host_rxd);
            #(BIT_NS*1.5);
            for (i = 0; i < 8; i = i + 1) begin
                b[i] = use_ft ? ft_uart_rx : host_rxd; #(BIT_NS);
            end
        end
    endtask
    task reg_write(input [7:0] a, input [7:0] d);
        begin uart_send(8'h57); uart_send(a); uart_send(d); end
    endtask
    task reg_read(input [7:0] a, output [7:0] d);
        begin fork begin uart_send(8'h52); uart_send(a); end uart_recv(d); join end
    endtask
    // same order as host/arm.py and reg_client.hpp
    task arm(input [7:0] proto, input [7:0] r1, input [7:0] r2, input [7:0] r3);
        begin
            reg_write(8'd4, proto); reg_write(8'd1, r1); reg_write(8'd2, r2);
            reg_write(8'd3, r3);    reg_write(8'd0, 8'h01);
        end
    endtask

    // ---- SPI master ----------------------------------------------------------
    reg [7:0] mg [0:7];
    task spi_xfer;                          // 8 bytes, A0..A7, in one CS window
        integer k, b; reg [7:0] tx; begin
            spi_cs = 1'b0; #(SPI_HALF_NS*2);
            for (k = 0; k < 8; k = k + 1) begin
                tx = 8'hA0 + k[7:0];
                for (b = 7; b >= 0; b = b - 1) begin
                    spi_mosi = tx[b]; #(SPI_HALF_NS);
                    spi_sclk = 1'b1; mg[k][b] = target_miso; #(SPI_HALF_NS);
                    spi_sclk = 1'b0;
                end
            end
            #(SPI_HALF_NS); spi_cs = 1'b1; #(SPI_HALF_NS);
        end
    endtask
    // the slave echoes the previous byte; `first` is the reply to byte 0
    function spi_ok(input [7:0] first, input [7:0] flip5);
        integer k; reg [7:0] e; begin
            spi_ok = 1'b1;
            for (k = 0; k < 8; k = k + 1) begin
                e = (k == 0) ? first : 8'hA0 + k[7:0] - 8'd1;
                if (k == 5) e = e ^ flip5;
                if (mg[k] !== e) begin
                    $display("  SPI frame %0d = 0x%02X, expected 0x%02X", k, mg[k], e);
                    spi_ok = 1'b0;
                end
            end
        end
    endfunction

    // ---- I2C master (clock-stretch aware) ------------------------------------
    integer big_count = 0, cur_byte = 0, stretch_at_byte = -1; real last_stretch_ns = 0;
    task i2c_start; begin
        m_sda_oe=1'b0; m_scl_oe=1'b0; #(SCL_HALF);
        m_sda_oe=1'b1; #(SCL_HALF); m_scl_oe=1'b1; #(SCL_HALF);
    end endtask
    task i2c_bit(input b);
        real t0; begin
            m_sda_oe = ~b; #(SCL_HALF);
            m_scl_oe = 1'b0; t0 = $realtime; wait (i2c_scl === 1'b1);
            if (($realtime - t0) > STRETCH_THRESH) begin
                big_count = big_count + 1; last_stretch_ns = $realtime - t0;
                stretch_at_byte = cur_byte;
            end
            #(SCL_HALF); m_scl_oe = 1'b1;
        end
    endtask
    task i2c_byte(input [7:0] d, output nack);
        integer i; begin
            for (i = 7; i >= 0; i = i - 1) i2c_bit(d[i]);
            m_sda_oe=1'b0; #(SCL_HALF); m_scl_oe=1'b0; wait (i2c_scl===1'b1); #(SCL_HALF);
            nack = i2c_sda; m_scl_oe = 1'b1; cur_byte = cur_byte + 1;
        end
    endtask
    task i2c_stop; begin
        m_sda_oe=1'b1; #(SCL_HALF); m_scl_oe=1'b0; wait (i2c_scl===1'b1); #(SCL_HALF);
        m_sda_oe=1'b0; #(SCL_HALF);
    end endtask
    reg [3:0] nack;
    task i2c_xfer; begin                    // address 0x42 + 3 data bytes
        cur_byte = 0; i2c_start;
        i2c_byte(8'h84, nack[0]); i2c_byte(8'hAA, nack[1]);
        i2c_byte(8'hBB, nack[2]); i2c_byte(8'hCC, nack[3]);
        i2c_stop;
    end endtask

    // ---- CAN transmitter -----------------------------------------------------
    reg [NBITS-1:0] bus_sample, sent;
    task can_frame;                         // idle, then one frame, sampled mid-bit
        integer i; begin
            bfm_tx = 1'b1; #(CAN_BIT_NS*20);
            for (i = 0; i < NBITS; i = i + 1) begin
                sent[i] = (i % 3 != 0); bfm_tx = sent[i];
                #(CAN_BIT_NS/2.0); bus_sample[i] = can_bus; #(CAN_BIT_NS/2.0);
            end
            bfm_tx = 1'b1; #(CAN_BIT_NS*20);
        end
    endtask

    // ---- heartbeat period, in clocks -----------------------------------------
    integer cyc = 0, hb_t0 = 0, hb_period = 0, hb_edges = 0;
    always @(posedge clk) cyc = cyc + 1;
    always @(posedge hb_fast) begin
        if (hb_edges > 0) hb_period = cyc - hb_t0;
        hb_t0 = cyc; hb_edges = hb_edges + 1;
    end

    // ---- tests ---------------------------------------------------------------
    integer i, clean; reg [7:0] d0, d1, d2, d3;
    initial begin
        $dumpfile("tb_hardfuzz_v1.vcd");
        $dumpvars(1, tb_hardfuzz_v1);
        $dumpvars(0, dut);

        // ===== power-on: CS is already low, as it can be when a target is running =====
        spi_cs = 1'b0;
        #2;
        check(in_reset && led_arm !== 1'b1, "power-on: in reset, not armed");
        check(host_rxd === 1'b1 && ft_uart_rx === 1'b1 && can_txd === 1'b1 &&
              spi_miso_oe === 1'b0 && trig_out === 1'b0,
              "power-on: outputs idle before the first clock");
        @(negedge in_reset);
        check(cyc >= 1000 && cyc <= 1100,
              "power-on: spi_miso_oe low although CS is low, until reset ends after ~1024 clocks");
        #1000 check(spi_miso_oe === 1'b1, "after reset: SPI is the default protocol");
        spi_cs = 1'b1; #1000;
        clean = 1;
        for (i = 0; i < 8; i = i + 1) begin
            reg_read(i[7:0], d0);
            if (d0 !== 8'h00) clean = 0;
        end
        check(clean, "after reset: all registers read 0");
        check(led_arm === 1'b0, "after reset: ARM LED off");

        // ===== SPI, armed by the ESP32 =====
        use_ft = 1'b0;
        spi_xfer;
        check(spi_ok(8'h00, 8'h00), "SPI: not armed, all frames clean");
        arm(8'd0, 8'd5, 8'd0, 8'd3);
        check(led_arm === 1'b1, "ESP32 UART: arming lights the ARM LED");
        trig_pulses = 0;
        spi_xfer;
        check(spi_ok(8'hA7, 8'h08), "SPI: frame 5 bit 3 flipped, other frames clean");
        check(trig_pulses == 1, "SPI: one trigger pulse");
        reg_read(8'h82, d2);
        check(d2 === 8'd1, "ESP32 UART: flip_count reads 1");
        use_ft = 1'b1;
        reg_read(8'h82, d2); reg_read(8'h01, d1);
        check(d2 === 8'd1 && d1 === 8'd5, "FT2232 UART: reads what the ESP32 armed");

        use_ft = 1'b0;
        // flip_count: once per flip that the target clocks in, whatever the bit; a frame that
        // the target never sends counts nothing (the transfer has frames 0 to 7)
        reg_read(8'h82, d0);
        for (i = 0; i < 8; i = i + 1) begin
            arm(8'd0, i[7:0], 8'd0, 8'd7 - i[7:0]); spi_xfer; reg_read(8'h82, d1);
            check(d1 === d0 + 8'd1, "SPI: flip_count rises by one for every frame and bit");
            d0 = d1;
        end
        arm(8'd0, 8'd8, 8'd0, 8'd7); spi_xfer; arm(8'd0, 8'd8, 8'd0, 8'd0); spi_xfer;
        reg_read(8'h82, d1);
        check(d1 === d0, "SPI: a frame after the end of the transfer does not count");
        arm(8'd0, 8'd5, 8'd0, 8'd3);

        // ===== the other buses see nothing while SPI is live and armed =====
        // (the monitors check that no line is driven)
        i2c_xfer;
        check(nack[0] === 1'b1, "SPI mode: I2C address not acknowledged");
        can_frame;
        check(bus_sample === sent, "SPI mode: CAN frame untouched");

        // ===== I2C, armed by the FT2232 =====
        i2c_may_drive = 1'b1;
        arm(8'd1, 8'd2, STRETCH_CYC[7:0], 8'd0);
        big_count = 0; trig_pulses = 0;
        i2c_xfer;
        check(nack === 4'b0000, "I2C: all bytes acknowledged");
        check(big_count == 1 && stretch_at_byte == 3, "I2C: one stretch, on the byte after target");
        check(last_stretch_ns > 15000.0 && last_stretch_ns < 21000.0, "I2C: stretch is about 20 us");
        check(trig_pulses == 1, "I2C: one trigger pulse");
        reg_read(8'h81, d1); reg_read(8'h82, d2);
        check({d2, d1} === 16'd1, "FT2232 UART: stretch_count reads 1");

        // ===== spi_miso stays hi-Z when SPI is not selected =====
        oe_seen = 1'b0;
        spi_xfer;
        check(!oe_seen, "I2C mode: spi_miso_oe stays low through an SPI transfer");

        // ===== CAN, armed by the ESP32 =====
        use_ft = 1'b0;
        reg_write(8'd0, 8'h00);
        check(led_arm === 1'b0, "disarm: ARM LED off");
        arm(8'd2, 8'd20, 8'd0, 8'd1);
        i2c_may_drive = 1'b0; can_may_force = 1'b1; trig_pulses = 0;
        can_frame;
        check(bus_sample === (sent & ~(45'd1 << 20)) && sent[20],
              "CAN: bit 20 forced dominant, all others untouched");
        reg_write(8'd3, 8'd6);
        can_frame;
        check(bus_sample === (sent & ~(45'h3F << 20)), "CAN: width 6 forces bits 20 to 25 only");
        check(trig_pulses == 2, "CAN: one trigger pulse per frame");
        reg_read(8'h80, d0); reg_read(8'h81, d1); reg_read(8'h82, d2); reg_read(8'h83, d3);
        check({d1, d0} === 16'd2, "CAN: corrupt_count reads 2");
        check({d3, d2} === 16'd3, "CAN: frame_count reads 3 (one passed in SPI mode)");
        // armed for CAN bit 5: SPI frame 5 and I2C byte 5 must not react to it
        reg_write(8'd1, 8'd5);
        oe_seen = 1'b0; trig_pulses = 0;
        spi_xfer; i2c_xfer;
        check(!oe_seen && nack[0] === 1'b1, "CAN mode: SPI and I2C stay released");
        check(trig_pulses == 0, "CAN mode: SPI and I2C traffic does not trigger");
        reg_write(8'd0, 8'h00);
        can_may_force = 1'b0;
        can_frame;
        check(bus_sample === sent, "CAN: disarmed, frame untouched");

        // ===== back to SPI without a reset =====
        arm(8'd0, 8'd5, 8'd0, 8'd3);
        spi_xfer;
        check(spi_ok(8'hA7, 8'h08), "SPI: works again after I2C and CAN");

        // ===== heartbeat =====
        wait (hb_edges >= 3);
        check(hb_period == 12_000, "heartbeat: period is CLK_HZ clocks (1 Hz at 12 MHz)");
`ifndef NETLIST
        check(dut.CLK_HZ == 12_000_000 && dut.u_core.CLK_HZ == 12_000_000,
              "heartbeat: default CLK_HZ is 12 MHz");
`endif

        check(glitches == 0, "no glitches on CAN, trigger, MISO enable, UART, ARM LED, I2C");
        check(mon_errors == 0, "monitors: idle levels, U16, UART pair, bus release");
        if (errors == 0) $display("ALL TESTS PASSED");
        else             $display("%0d TEST(S) FAILED", errors);
        $finish;
    end

    initial begin #60_000_000; $display("FAIL: TIMEOUT"); $finish; end
endmodule
