# app/ — HardFuzz v2 phone app (BLE client)

The phone app for the **computer-free** HardFuzz: connect to the board over Bluetooth, push
a campaign, watch results stream in live, and export the evidence report. It talks to the
ESP32-S3 controller ([firmware/esp32/](../firmware/esp32/)); see
[docs/HardFuzz_v2_Standalone.md](../docs/HardFuzz_v2_Standalone.md) for the whole picture.

**State:** `flutter analyze` finds nothing (Flutter 3.50.4), and the unit and widget tests in `test/`
pass. The app has **never been built for a phone** or talked to a board.

## Layout

Flutter/Dart, one codebase for iOS + Android. `flutter_reactive_ble` is the BLE central, `pdf`
writes the report and `printing` shares it.

```
app/
  pubspec.yaml
  lib/
    main.dart          app entry (MaterialApp)
    models.dart        campaigns, the Status/Result decoders, one run, refusal codes
    presets.dart       built-in campaigns, the same faults as host/campaigns/*.json
    report.dart        the evidence report: rows, verdicts, PDF
    hardfuzz_ble.dart  BLE client: scan/connect, subscribe, push campaign, control
    store.dart         shared state: the connection and the latest run
    screens/
      connect_screen.dart    permissions, scan, connect
      campaign_screen.dart   Device Info, pick a preset, Push & Run
      run_screen.dart        live progress, streaming results, Stop
      report_screen.dart     summary, traceability table, Export PDF
  test/                decoders, presets against host/campaigns/, report, screens
```

## GATT contract

Service `00000000-0001-0000-6861-72647a7a7566` (from `firmware/.../hf_config.hpp`):

| Char | UUID suffix | Op | Payload |
|---|---|---|---|
| Info | `…0010` | Read | device info string, ends with the state of FPGA and `VREF` |
| Campaign | `…0011` | Write | campaign JSON, chunked; a single `0x00` byte ends it |
| Control | `…0012` | Write | `[opcode]` — `0x01` START, `0x02` STOP, `0x10` ARM `{proto,a:u16le,b:u16le}` |
| Status | `…0013` | Read, Notify | `[state][done:u16le][total:u16le][id]` |
| Result | `…0014` | Notify | `[observed][pass] "id\0detail"` |

States: 0 idle, 1 running, 2 done, 3 stopped early. The decoders in
[`models.dart`](lib/models.dart) must match
[`ble_protocol.hpp`](../firmware/esp32/main/ble_protocol.hpp). The board answers a write that it
refuses with an ATT error; the codes are in
[firmware/esp32/README.md](../firmware/esp32/README.md). The app does not use ARM.

## What the report claims

Its rows are the planned faults, not the results that arrived. A test has one of three verdicts:

- **PASS / FAIL**: the target answered, and did or did not do what the requirement demands.
- **NOT RUN**: the board says "test did not run", or no result arrived. This is no evidence about the
  target, so "Observed" stays empty.

If the campaign was stopped, the connection was lost, or any test did not run, the report starts
with a red **INCOMPLETE** line. A lost connection cannot be resumed: the board stops the campaign.

## Build

```bash
cd app
flutter create --empty --platforms=android,ios .     # generates android/ and ios/, not in git
flutter pub get
flutter analyze && flutter test
flutter run                                          # on a real phone: BLE does not work in a simulator
```

After `flutter create`, add the Bluetooth permissions. Android, in
`android/app/src/main/AndroidManifest.xml`, above `<application`:

```xml
<uses-permission android:name="android.permission.BLUETOOTH_SCAN" android:usesPermissionFlags="neverForLocation" />
<uses-permission android:name="android.permission.BLUETOOTH_CONNECT" />
<uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" android:maxSdkVersion="30" />
<uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" android:maxSdkVersion="30" />
```

iOS, in `ios/Runner/Info.plist`:

```xml
<key>NSBluetoothAlwaysUsageDescription</key>
<string>HardFuzz connects to the fault-injection board over Bluetooth.</string>
```
