// hardfuzz_ble.dart — BLE client for the HardFuzz v2 controller.
//
// GATT contract (see firmware/esp32/main/hf_config.hpp + ble_protocol.hpp):
//   Service   00000000-0001-0000-6861-72647a7a7566
//   Info      ...0010  Read          device info string, with the state of the board
//   Campaign  ...0011  Write         campaign JSON, chunked; a single 0x00 byte ends it
//   Control   ...0012  Write         [opcode] 0x01=START 0x02=STOP 0x10=ARM{proto,a,b}
//   Status    ...0013  Read, Notify  [state][done:u16le][total:u16le][id]
//   Result    ...0014  Notify        [observed][pass] "id\0detail"
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'package:flutter_reactive_ble/flutter_reactive_ble.dart';
import 'package:permission_handler/permission_handler.dart';
import 'models.dart';

class HardFuzzBle {
  HardFuzzBle({required this.onStatus, required this.onResult, required this.onDisconnected});

  final void Function(CampaignStatus) onStatus;
  final void Function(FaultResult) onResult;
  final void Function() onDisconnected; // not called for disconnect()

  // The plugin reads the phone's Bluetooth state when it is created, and Android does not report
  // a permission that is granted later. So askPermission() comes first.
  late final _ble = FlutterReactiveBle();

  static final _svc = Uuid.parse('00000000-0001-0000-6861-72647a7a7566');
  static final _info = Uuid.parse('00000000-0010-0000-6861-72647a7a7566');
  static final _campaign = Uuid.parse('00000000-0011-0000-6861-72647a7a7566');
  static final _control = Uuid.parse('00000000-0012-0000-6861-72647a7a7566');
  static final _status = Uuid.parse('00000000-0013-0000-6861-72647a7a7566');
  static final _result = Uuid.parse('00000000-0014-0000-6861-72647a7a7566');

  // Control opcodes (match ble_protocol.hpp)
  static const _ctlStart = 0x01, _ctlStop = 0x02;

  static const _packet = 160; // the longest Result, and what the app sends at once

  String? _deviceId;
  StreamSubscription<ConnectionStateUpdate>? _link;
  final _notifications = <StreamSubscription<List<int>>>[];

  /// Android 12 and later ask for Bluetooth, older versions ask for the location. iOS asks by itself.
  static Future<void> askPermission() async {
    if (!Platform.isAndroid) return;
    await [
      Permission.bluetoothScan,
      Permission.bluetoothConnect,
      Permission.locationWhenInUse,
    ].request();
  }

  Stream<BleStatus> get phoneStatus => _ble.statusStream;

  /// Scan for devices advertising the HardFuzz service.
  Stream<DiscoveredDevice> scan() =>
      _ble.scanForDevices(withServices: [_svc], scanMode: ScanMode.lowLatency);

  /// Throws if it fails, and is then disconnected.
  Future<void> connect(String deviceId) async {
    await disconnect();
    _deviceId = deviceId;
    final connected = Completer<void>();
    void ended(String why) {
      if (!connected.isCompleted) {
        connected.completeError(Exception(why));
      } else if (_deviceId != null) {
        disconnect().ignore();
        onDisconnected();
      }
    }

    _link = _ble.connectToDevice(id: deviceId, connectionTimeout: const Duration(seconds: 10)).listen((u) {
      if (u.connectionState == DeviceConnectionState.connected) {
        if (!connected.isCompleted) connected.complete();
      } else if (u.connectionState == DeviceConnectionState.disconnected) {
        ended(u.failure?.message ?? 'The board closed the connection.');
      }
    }, onError: (Object e) => ended('$e'), onDone: () => ended('The connection ended.'));

    try {
      await connected.future.timeout(const Duration(seconds: 15));
      final mtu = await _ble.requestMtu(deviceId: deviceId, mtu: 247);
      // Android returns the MTU, of which 3 bytes are overhead. iOS returns what is left for data.
      final room = Platform.isAndroid ? mtu - 3 : mtu;
      if (room < _packet) {
        throw Exception('This phone takes only $room bytes per message, and results need $_packet.');
      }
      _subscribe(_status, (b) => onStatus(CampaignStatus.decode(b)), ended);
      _subscribe(_result, (b) => onResult(FaultResult.decode(b)), ended);
      if (_deviceId == null) throw Exception('The board closed the connection.');
    } catch (_) {
      await disconnect();
      rethrow;
    }
  }

  Future<void> disconnect() async {
    _deviceId = null;
    for (final n in _notifications) {
      n.cancel().ignore();
    }
    _notifications.clear();
    final link = _link;
    _link = null;
    await link?.cancel();
  }

  // The phone handles Bluetooth requests in order, so a START that follows finds this in place. If
  // it fails, no results would come: that ends the connection.
  void _subscribe(Uuid chr, void Function(List<int>) onData, void Function(String) onFailure) {
    _notifications.add(_ble
        .subscribeToCharacteristic(_qc(chr))
        .listen(onData, onError: (Object e) => onFailure('$e')));
  }

  QualifiedCharacteristic _qc(Uuid chr) {
    final id = _deviceId;
    if (id == null) throw Exception('Not connected to the board.');
    return QualifiedCharacteristic(serviceId: _svc, characteristicId: chr, deviceId: id);
  }

  Future<void> _write(Uuid chr, List<int> value) async =>
      _ble.writeCharacteristicWithResponse(_qc(chr), value: value);

  Future<String> readInfo() async {
    // iOS never ends a read whose connection is lost. The next connection's read would answer it.
    final link = _link;
    final value = await _ble.readCharacteristic(_qc(_info)).timeout(const Duration(seconds: 5));
    if (_link != link) throw Exception('The board closed the connection.');
    return utf8.decode(value, allowMalformed: true);
  }

  /// Push a campaign: the JSON in pieces, then the 0x00 terminator.
  Future<void> pushCampaign(Campaign c) async {
    final bytes = utf8.encode(c.toJsonString());
    try {
      for (var i = 0; i < bytes.length; i += _packet) {
        await _write(_campaign, bytes.sublist(i, min(i + _packet, bytes.length)));
      }
    } catch (_) {
      // the board would put the next campaign behind the pieces that it already has
      await _write(_campaign, [0x00]).catchError((_) {});
      rethrow;
    }
    await _write(_campaign, [0x00]);
  }

  Future<void> start() => _write(_control, [_ctlStart]);
  Future<void> stop() => _write(_control, [_ctlStop]);
}
