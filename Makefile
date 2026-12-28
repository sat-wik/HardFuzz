# HardFuzz build shortcuts.
# Cmod A7-35T by default; for the A7-15T:  make bit PART=xc7a15tcpg236-1
TOP  ?= spi_inject_top
PART ?= xc7a35tcpg236-1

.PHONY: sim sim-all sim-echo sim-pulse sim-ctrl sim-spi sim-i2c sim-can sim-multi sim-board sim-can-sweep \
        wave clean bit prog prog-flash prog-vivado bit-ice40 prog-ice40 sim-ice40

# Fast simulation (Icarus) — the primary verifier until instruments arrive.
sim: sim-all

sim-all:
	@for tb in tb_uart_echo tb_pulse_meter tb_ctrl_regs tb_spi_inject tb_i2c_inject tb_can_inject tb_multi_inject tb_hardfuzz_v1 tb_can_campaign; do \
	  echo "=== $$tb ==="; ./sim/run_icarus.sh $$tb | grep -E 'PASS|FAIL|ALL|TEST'; echo; \
	done

sim-echo:
	./sim/run_icarus.sh tb_uart_echo

sim-pulse:
	./sim/run_icarus.sh tb_pulse_meter

sim-ctrl:
	./sim/run_icarus.sh tb_ctrl_regs

sim-spi:
	./sim/run_icarus.sh tb_spi_inject

sim-i2c:
	./sim/run_icarus.sh tb_i2c_inject

sim-can:
	./sim/run_icarus.sh tb_can_inject

sim-multi:
	./sim/run_icarus.sh tb_multi_inject

# The custom board's top level (rtl/hardfuzz_v1_top.v)
sim-board:
	./sim/run_icarus.sh tb_hardfuzz_v1

# Every CAN fault against two simulated CAN nodes (about a minute), then compare the outcome
# with the verdicts that host/campaigns/can*.json expect.
sim-can-sweep:
	./sim/run_icarus.sh tb_can_campaign > /dev/null
	vvp build/sim/tb_can_campaign.out +SWEEP > build/sim/can_sweep.txt
	python3 sim/check_can_campaigns.py build/sim/can_sweep.txt

# Run a sim and open its waveform in Surfer.  make wave WAVE=tb_spi_inject
WAVE ?= tb_spi_inject
wave:
	./sim/run_icarus.sh $(WAVE)
	surfer $(WAVE).vcd

# Synthesis + place/route + bitstream (Vivado). Vivado has no macOS build — run this
# on a Linux box / cloud instance (see docs/vivado-cloud.md), then copy the .bit back.
bit:
	vivado -mode batch -source scripts/build.tcl -tclargs $(PART) $(TOP)

# Program the board from macOS with openFPGALoader (native, no Vivado needed).
# Loads to SRAM (volatile). Board is the A7-35T; for the 15T: make prog BOARD=cmoda7_15t
BOARD ?= cmoda7_35t
prog:
	openFPGALoader -b $(BOARD) build/vivado/$(TOP).bit

# Persist the bitstream to the Cmod's SPI flash (survives power cycle).
prog-flash:
	openFPGALoader -b $(BOARD) -f build/vivado/$(TOP).bit

# Program via Vivado's own tools (only if you're on the Linux/cloud box).
prog-vivado:
	vivado -mode batch -source scripts/program.tcl -tclargs build/vivado/$(TOP).bit

# --- HardFuzz v1 board (iCE40HX4K-TQ144): yosys + nextpnr-ice40 + icestorm, all local ---
# `make bit-ice40` builds build/ice40/hardfuzz_v1.bin and stops if it misses 12 MHz.
# `make prog-ice40` writes it to the config flash through J1 "FPGA USB".
ICE_TOP := hardfuzz_v1_top
ICE_PCF := constraints/hardfuzz_v1.pcf
ICE_OUT := build/ice40/hardfuzz_v1
ICE_SRC := $(sort $(wildcard rtl/*.v rtl/*/*.v))

bit-ice40: $(ICE_OUT).bin

$(ICE_OUT).json: $(ICE_SRC)
	@mkdir -p $(@D)
	yosys -q -l $(ICE_OUT)_yosys.log -p 'synth_ice40 -top $(ICE_TOP) -json $@' $(ICE_SRC)

$(ICE_OUT).asc: $(ICE_OUT).json $(ICE_PCF)
	nextpnr-ice40 --hx8k --package tq144:4k --freq 12 --pcf $(ICE_PCF) --json $< --asc $@

$(ICE_OUT).bin: $(ICE_OUT).asc
	icepack $< $@

prog-ice40: $(ICE_OUT).bin
	iceprog $<

# The board testbench on the yosys netlist. It needs yosys, so `make sim` leaves it out.
# It also catches glitches between LUTs, which the RTL simulation cannot show.
$(ICE_OUT)_net.v: $(ICE_OUT).json
	yosys -q -p 'read_json $<; rename $(ICE_TOP) hardfuzz_v1_net; write_verilog -noattr $@'

sim-ice40: $(ICE_OUT)_net.v
	@mkdir -p build/sim
	iverilog -g2012 -DNETLIST -s tb_hardfuzz_v1 -o build/sim/tb_hardfuzz_v1_net.out \
	    $(ICE_SRC) $< $$(yosys-config --datdir)/ice40/cells_sim.v \
	    $$(yosys-config --datdir)/simcells.v sim/tb_hardfuzz_v1.v
	vvp build/sim/tb_hardfuzz_v1_net.out

clean:
	rm -rf build *.vcd *.jou *.log .Xil
