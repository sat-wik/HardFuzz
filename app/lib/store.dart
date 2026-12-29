// store.dart — shared state: the connection to the board, and the latest run.
import 'package:flutter/foundation.dart';
import 'hardfuzz_ble.dart';
import 'models.dart';

class Store extends ChangeNotifier {
  static final Store i = Store._();
  Store._();

  // Listens from connect() on, not only while a screen is open: results come once.
  late final ble = HardFuzzBle(
    onStatus: (s) {
      run?.onStatus(s);
      notifyListeners();
    },
    onResult: (r) {
      run?.results.add(r);
      notifyListeners();
    },
    onDisconnected: _disconnected,
  );

  bool connected = false;
  String deviceInfo = '';
  Run? run;

  Future<void> connect(String deviceId) async {
    await ble.connect(deviceId);
    connected = true;
    await refreshInfo();
  }

  Future<void> disconnect() async {
    await ble.disconnect();
    _disconnected();
  }

  void _disconnected() {
    connected = false;
    run?.onDisconnected();
    notifyListeners();
  }

  Future<void> refreshInfo() async {
    deviceInfo = await ble.readInfo();
    notifyListeners();
  }

  Future<void> pushAndStart(Campaign c) async {
    await refreshInfo();
    await ble.pushCampaign(c);
    run = Run(c); // before START: the first notification can overtake the answer to it
    try {
      await ble.start();
    } catch (_) {
      run = null;
      rethrow;
    } finally {
      notifyListeners();
    }
  }
}
