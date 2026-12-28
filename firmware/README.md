# firmware/ — STM32F446RE (NUCLEO) DUT masters

Three apps for the NUCLEO DUT: `main.c` (SPI), `main_i2c.c` (I2C), and `main_multi.c`
(combined SPI+I2C+CAN, for the custom board and `multi_inject_top`). Build one with `make APP=<name>`. The SPI app
is documented first, then I2C, then the combined firmware.

The STM32 is both the Device Under Test and the test instrument: it clocks SPI frames
into the FPGA, reads back the echo, and self-reports over the ST-Link virtual COM
port. When the FPGA injector is armed, one bit comes back flipped and the STM32 names
it — the Month 1 exit criterion, no logic analyzer required.

Bare-metal, no HAL. `main.c` and `main_i2c.c` run on the reset-default **16 MHz HSI** clock.
`main_multi.c` makes the same 16 MHz from the ST-LINK's 8 MHz clock, because CAN needs its
accuracy, and falls back to the HSI without it. Built and vector-table-verified on Arm GNU Toolchain 15.2.

## Build & flash

```
brew install --cask gcc-arm-embedded    # arm-none-eabi-gcc
brew install stlink                      # st-flash (uses the NUCLEO's onboard ST-Link)

cd firmware
make            # -> build/main.bin  (SPI); make APP=main_i2c -> build/main_i2c.bin
make flash      # writes to 0x08000000 and resets (add APP=main_i2c for the I2C app)
```

Each app builds to its own `build/<app>.bin`, so switching `APP` always rebuilds
(no stale-binary surprises). Drag-drop flashing: `cp build/main.bin /Volumes/<NUCLEO>/`.
(`make flash-openocd` is there if you prefer OpenOCD.)

## Wiring — do this with both boards powered off

STM32 Arduino header → Cmod A7 Pmod JA (6 jumper wires):

| STM32 pin | Arduino | signal | Cmod JA |
|---|---|---|---|
| PA5 | D13 | SPI1_SCK  | JA1 `spi_sclk` |
| PA7 | D11 | SPI1_MOSI | JA2 `spi_mosi` |
| PA6 | D12 | SPI1_MISO | JA3 `spi_miso` (FPGA drives this) |
| PB6 | D10 | CS (GPIO) | JA4 `spi_cs_n` |
| GND | GND | ground    | JA GND |
| —   | —   | (optional) trig | JA9 `trig_out` → a scope later |

**⚠️ Use the `D13/D12/D11/D10` digital-header labels — NOT `A5/A6/A7`.** On the NUCLEO,
`A5` is Arduino *analog* pin 5 (= PC0), a different pin. `PA5` is Arduino **D13**.
D13/D12/D11/D10 sit four-in-a-row on the right-side digital header, with a GND pin
just above them near AREF.

**Common ground is required.** Both boards run 3.3 V I/O, so no level shifting.
Pmod JA pin order per the Digilent pinout: top row JA1–JA4 (pin1..4), and a GND pin
on each row — see constraints/cmod_a7.xdc for the exact FPGA pins.

## Run the demo

1. Program the FPGA with `spi_inject_top` (repo root: `make bit && make prog`).
2. `make flash` this firmware onto the NUCLEO.
3. Open the STM32 console: `screen /dev/tty.usbmodem<ST-Link> 115200`
   (on macOS the ST-Link VCP shows up as `usbmodem…`).
4. **Loopback check (injector off):** press the blue button (B1). You should see a
   clean table — each frame's `recv` equals the previous frame's `sent`, result `ok`.
   That proves the SPI wiring and the FPGA slave before any injection.
5. **Arm the injector** from a second terminal, over the Cmod's USB port:
   ```
   pip install pyserial
   python3 ../host/arm.py --port /dev/tty.usbserial-XXXX arm --frame 5 --bit 3
   ```
6. Press B1 again. Frame 5 now comes back with bit 3 flipped and the STM32 prints
   `FLIP bit 3`. Because the FPGA resets its frame counter each CS transaction, every
   button press injects again — no need to re-arm.

Typical output:
```
frame  sent  recv  expect  result
  1    0xA1  0xA0  0xA0   ok
  ...
  5    0xA5  0xAC  0xA4   FLIP bit 3
  ...
--> injected fault observed on 1 frame(s)
```

## Run command (for `hardfuzz run` live mode)

Both apps also accept a **`'R'`** byte over this same UART: it runs one campaign and
prints a machine-parseable `RESULT <0|1> <detail>` line (1 = fault observed). That's how
the host `hardfuzz run --dut-port …` executes campaigns and collects real pass/fail
verdicts. The blue button still works for manual runs.

## Notes / limits

- SPI is 500 kHz (fPCLK/32). The FPGA oversamples at 12 MHz, so keep SPI ≲ 2 MHz
  unless you raise the FPGA clock with an MMCM.
- The green LED LD2 shares PA5 with SPI1_SCK, so it is not used here.
- `recv` for frame 0 is the pipeline fill (previous transaction's last byte) and is
  intentionally not checked.

---

# I2C master (Month 2) — `main_i2c.c`

Second app for the same NUCLEO, driving the FPGA's `i2c_inject_top` (I2C slave, clock-
stretch injection). Build/flash it with `APP=main_i2c`:

```
cd firmware
make APP=main_i2c
make flash APP=main_i2c
```

Wiring (STM32 Arduino header → Cmod A7 Pmod JA):

| STM32 pin | Arduino | signal | Cmod JA |
|---|---|---|---|
| PB8 | D15 | I2C1_SCL | JA7 `i2c_scl` |
| PB9 | D14 | I2C1_SDA | JA8 `i2c_sda` |
| GND | GND | ground | JA GND |

I2C is **open-drain** — both sides enable internal pull-ups, but they're weak. If the
bus is unreliable, add external **~4.7 kΩ pull-ups** from SCL and SDA to 3.3 V (a
breadboard makes this easy). Slave address is `0x42`.

## Run the I2C demo

1. Build & flash the **I2C bitstream** to the Cmod (on the Linux/cloud box):
   `make bit TOP=i2c_inject_top`, copy the `.bit` back, then `make prog-flash TOP=i2c_inject_top`.
2. `make flash APP=main_i2c` this firmware onto the NUCLEO.
3. Open the console (`115200`) and press **B1** — the STM32 writes address + 4 bytes and
   prints each byte's transfer time. With the injector disarmed, every byte is ~90 µs:
   ```
   dbyte  time(us)  result
     0     90       ok
     1     90       ok
     2     90       ok
     3     90       ok
   total ~450 us  --> clean
   ```
4. **Arm** over the Cmod USB (small stretch, ~200 µs = 2400 cycles):
   ```
   python3 ../host/arm.py --port /dev/tty.usbserial-XXXX i2c --byte 2 --stretch 2400
   ```
5. Press B1 again → the byte after the target reads much longer (e.g. ~290 µs). For a
   long stretch — `i2c --byte 2 --stretch 60000` (~5 ms) — the STM32 blows past its 2 ms
   timeout and prints `TIMEOUT (slave stretched) - aborting` — the injected fault,
   caught by the master.

## I2C notes / limits

- I2C is 100 kHz standard mode (so each byte is ~90 µs even when clean).
- Software timeout per byte is ~2 ms; a stretch longer than that trips it (the dramatic
  "master timeout" case). Shorter stretches just show up as a slow byte.
- The stretch is felt on the byte *after* the targeted one (the slave holds SCL low
  after that byte's ACK), so target byte 2 shows up as a slow byte 3.

---

# Combined firmware — `main_multi.c`

One firmware that drives SPI, I2C **and** CAN, matching the FPGA's combined tops
(`hardfuzz_v1_top` on the custom board; `multi_inject_top` on the Cmod, without CAN),
so you switch protocols with no reflash on either side. Wire all buses at once and select in
software. On the Cmod: SPI on JA1–4, I2C on JA7/JA8, shared GND.

```
make APP=main_multi
make flash APP=main_multi        # or: cp build/main_multi.bin /Volumes/<NUCLEO>/
```

Command protocol over the ST-Link VCP: **`S`** = select SPI, **`I`** = select I2C,
**`C`** = select CAN, **`R`** = run the selected protocol once. Each run prints
`RESULT <code> <detail>`: `1` = fault detected, `0` = no fault seen, `E` = the test itself did
not work, for example because the bus is not connected. The blue button runs
the currently-selected protocol. The host `hardfuzz` CLI sends `{proto, 'R'}` per fault,
so a single mixed campaign can run live with zero reflashing. (The standalone firmwares ignore the
leading `S`/`I` byte and just run on `R`, so the CLI works with all three firmwares unchanged.)

On SPI, more than one wrong bit counts as `E`: the injector flips one bit per run, so more than
that means a wire is loose or the FPGA is not running.

## CAN (custom board only, not run on hardware yet)

CAN1 of the STM32 sends one frame and CAN2 receives and acknowledges it. A CAN node that is
alone on the bus never gets an acknowledge, so it reports an error on every frame, armed or not.
Using both controllers avoids a second board, but each needs its own transceiver.

**You need two SN65HVD230 modules (3.3 V).** The CAN pins are only on the NUCLEO's long outer
connectors (CN7 and CN10, the "morpho" pins), not on the Arduino headers:

| Module | Pin | NUCLEO |
|---|---|---|
| 1 | D (TXD, CTX) | PA12 = CN10 pin 12 |
| 1 | R (RXD, CRX) | PA11 = CN10 pin 14 |
| 2 | D (TXD, CTX) | PB13 = CN10 pin 30 |
| 2 | R (RXD, CRX) | PB12 = CN10 pin 16 |
| both | 3V3 | CN7 pin 16 |
| both | GND | CN10 pin 20 (or pin 9) |

D goes to TX and R goes to RX. They are not crossed over like a UART.

Bus: join CANH, CANL and GND of both modules and of the HardFuzz terminal J5 (1 CANH, 2 CANL,
3 GND), with HardFuzz between the two modules. **Exactly two 120 ohm terminations** belong on the
bus. Most modules carry one each, so leave the JP1 shunts on the HardFuzz board off. With
everything unpowered, a meter across CANH and CANL should read about 60 ohm.

Run it from a PC, starting with the injector off. This needs the NUCLEO's UART on the ST-LINK,
as it is by default:

```
make APP=main_multi && make flash APP=main_multi
#   on the console of the ST-LINK port: C, then R      -> RESULT 0 CAN clean
make -C ../host
../host/build/hardfuzz run ../host/campaigns/can.json --arm-port <FPGA port> --dut-port <ST-LINK port>
```

The FPGA port is the **second** of the two serial ports that J1 ("FPGA USB") brings up. With the
wrong one the FPGA is never armed, and every scenario reports "CAN clean".

| Message | Look at |
|---|---|
| `E CAN needs the 8 MHz clock from the ST-LINK` | NUCLEO revision C-01, or changed solder bridges. Needs SB16, SB50 and SB54 closed and SB55 open (ST manual UM1724, "OSC clock supply"). The clock comes from the ST-LINK, so also try powering the NUCLEO through its USB port |
| `E CAN bus stuck dominant` | module power, a D wire held low |
| `E CAN1 cannot see its own frame` | module 1, its D and R wires swapped, CANH and CANL shorted together |
| `E CAN no acknowledge`, `E CAN2 received nothing` | module 2: power, R wire, CANH and CANL |
| `E CAN2 cannot drive the bus` | module 2: D wire |
| a fault is reported with the injector off | termination, missing ground wire |

- 500 kbit/s, standard ID 0x555, data A5 5A 0F F0, sampled at 87.5 % of the bit.
- The frame is sent once. CAN normally repeats a failed frame by itself. The injector usually
  misses that repeat (see "Known limit" in the main README), so it would arrive intact and hide
  the fault.
- Both controllers are reset before each run, so error counts do not add up over a campaign.
- `make test` runs all three firmwares and the CAN driver on the PC against models of the STM32's
  registers.
