# firmware/esp32/ — HardFuzz v2 standalone controller (ESP32-S3)

The on-board brain for the **computer-free** HardFuzz: an ESP32-S3 runs the campaign engine
and streams results to a phone app over BLE, replacing the host PC. See
[docs/HardFuzz_v2_Standalone.md](../../docs/HardFuzz_v2_Standalone.md) for the architecture.

**State:** it builds with ESP-IDF v5.5.7 without warnings, and its campaign logic passes tests on
a PC. It has never run on a board. See "What is tested" below.

## The key idea: the engine is reused verbatim

The host campaign engine ([`host/include/hardfuzz/`](../../host/include/hardfuzz/)) is
**header-only C++17**, so this firmware `#include`s the exact same headers. The whole
hardware dependency of the engine is **one class** — `EspUartTransport` — a `hardfuzz::Transport`
over an ESP-IDF UART. It's used twice: once for the FPGA `ctrl_regs` (via `RegClient`) and once
for the DUT (via the existing `SerialDutRunner`). The campaign loop is the PC's `CampaignRunner`
too, so every scenario ends with a disarm.

After arming, the loop reads the fault back from the FPGA, and after the target's answer it checks
that the FPGA's injection counter has moved. If not, the scenario fails with "test did not run".
Otherwise a missing FPGA or a loose bus wire would look like a target that tolerates everything.

## Layout

```
firmware/esp32/
  CMakeLists.txt            top-level ESP-IDF project
  sdkconfig.defaults        target esp32s3, 8 MB flash, NimBLE peripheral, C++ exceptions
  main/
    CMakeLists.txt          component; adds ../../../host/include (the engine)
    hf_config.hpp           pin map (matches gen/esp32_sheet.py) + BLE UUIDs
    esp_uart_transport.hpp  EspUartTransport : hardfuzz::Transport   ← the only glue
    board_sense.hpp         is the FPGA configured, does the target supply VREF
    ble_protocol.hpp        the bytes of Control, Status and Result, and the refusal codes
    ble_service.hpp/.cpp    NimBLE: advertising, the GATT service, notifications
    controller.hpp          what the phone's commands do; no ESP-IDF in it
    main.cpp                wires engine + UARTs + BLE, starts the worker task
  test/
    test_controller.cpp     controller.hpp on a PC, against models of FPGA, target and phone
```

Two tasks. The NimBLE task only checks a command and passes it on. The worker task is the only
one that uses the two UARTs, so a command can never disturb a scenario halfway.

## What is tested

| Piece | State |
|---|---|
| `controller.hpp`, `ble_protocol.hpp` and the engine | Tested on a PC: `make -C firmware test-esp32` |
| Whole firmware | Compiles and links; it fills 55% of the 1 MB app partition |
| `ble_service.cpp`, `board_sense.hpp`, `esp_uart_transport.hpp`, `main.cpp` | Written against the v5.5.7 sources and the `bleprph` example. **Never run** |

## Build & flash

Use ESP-IDF v5.5.7, the version this was built with. Run its `install.sh esp32s3` once, then:

```bash
. ~/tools/esp-idf-v5.5.7/export.sh               # wherever ESP-IDF is
cd firmware/esp32
idf.py set-target esp32s3
idf.py build
idf.py -p /dev/tty.usbmodemXXXX flash monitor    # program over the ESP's USB-C (native USB)
```

If `export.sh` says that the Python environment is missing, `python3` is now another version than
at install time. Point it at the one that was installed, for example
`export IDF_PYTHON_ENV_PATH=~/.espressif/python_env/idf5.5_py3.13_env`, and source it again.

## Wiring (matches the schematic — gen/esp32_sheet.py)

| ESP32-S3 | net | goes to |
|---|---|---|
| IO17 | `HOST_TXD` | FPGA `uart_rx` (arm faults over `ctrl_regs`) |
| IO18 | `HOST_RXD` | FPGA `uart_tx` (read status) |
| IO4  | `DUT_TXD`  | DUT header J7 pin 1, through U13 (drive the target) |
| IO5  | `DUT_RXD`  | DUT header J7 pin 2, through U10 (read `RESULT`) |
| IO2  | `ESP_STAT` | BLE/activity LED |
| IO21 | `FPGA_CRESET` | FPGA reset, active low. Open-drain only, never drive it high |
| IO14 | `FPGA_DONE` | FPGA CDONE, high when the FPGA is configured |
| IO1  | `VREF_SENSE` | target `VREF` / 4 (ADC1_CH0) |
| USB  | —          | USB-C J6 (program + power) |

The DUT UART runs at `VREF` level. It works only when the target supplies `VREF` (for example on J7 pin 4) and
the FPGA is configured, because CDONE enables U10 and U13. **Device Info** therefore ends with both,
for example "FPGA ready  VREF 3.2 V", and "no answer from the DUT" names the voltage too. They are
only shown: a low `VREF` does not stop a campaign. The firmware does not use IO21 yet.

## Flow

1. Phone connects, reads **Device Info**.
2. Phone writes the **Campaign** JSON (chunked, up to 32 KB; a single `0x00` byte ends it). A
   campaign with a mistyped protocol or a number that the FPGA cannot hold is refused as a whole.
3. Phone writes **Control: START** (`0x01`) → the worker runs the coverage-guided loop.
4. **Status** names each scenario as it starts, **Result** streams its outcome. The app renders
   and exports the IEC 61508 / ISO 26262 evidence report.

The injector is disarmed at boot, after every scenario, and on START, STOP (`0x02`) or a
disconnect. STOP and a disconnect take effect after the scenario that is running, at most about
2 s. A **manual arm** (`0x10`, protocol, a, b) stays armed until STOP, START or a disconnect;
Status then says "armed" or "FPGA does not answer".

A refused write comes back as an ATT error, which the app translates (`errorText` in
`app/lib/models.dart`):

| ATT error | Meaning |
|---|---|
| `0x99` | busy: a campaign is running |
| `0x9A` | START without a campaign |
| `0x9B` | the campaign is not valid JSON, is empty, or has a fault that cannot be injected |
| `0x9C` | the campaign is too long |
| `0x9D` | unknown command, or a manual arm that is too short or out of range |

## Known limits

- **No pairing.** Anyone in Bluetooth range can connect and inject faults while no other phone is
  connected.
- Results are not stored. If the phone disconnects, the campaign ends and must run again.
