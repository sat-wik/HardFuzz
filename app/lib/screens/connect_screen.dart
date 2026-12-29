// connect_screen.dart — scan for the HardFuzz board and connect.
import 'dart:async';
import 'package:flutter_reactive_ble/flutter_reactive_ble.dart';
import 'package:material_ui/material_ui.dart';
import '../hardfuzz_ble.dart';
import '../models.dart';
import '../store.dart';
import 'campaign_screen.dart';

class ConnectScreen extends StatefulWidget {
  const ConnectScreen({super.key});
  @override
  State<ConnectScreen> createState() => _ConnectScreenState();
}

class _ConnectScreenState extends State<ConnectScreen> {
  final _devices = <String, DiscoveredDevice>{};
  StreamSubscription<BleStatus>? _phone;
  StreamSubscription<DiscoveredDevice>? _scan;
  BleStatus _phoneStatus = BleStatus.unknown;
  String? _connecting;
  String? _error;

  @override
  void initState() {
    super.initState();
    _begin();
  }

  Future<void> _begin() async {
    setState(() => _error = null);
    try {
      await HardFuzzBle.askPermission();
    } catch (e) {
      if (mounted) setState(() => _error = errorText(e));
    }
    if (!mounted) return;
    _phone ??= Store.i.ble.phoneStatus.listen((s) {
      setState(() => _phoneStatus = s);
      if (s == BleStatus.ready && _connecting == null) _startScan();
    });
    _startScan();
  }

  void _startScan() {
    _scan?.cancel();
    setState(_devices.clear);
    _scan = Store.i.ble.scan().listen((d) => setState(() => _devices[d.id] = d), onError: (Object e) {
      // while Bluetooth is off or not allowed, _hint says so in better words
      if (_phoneStatus == BleStatus.ready) setState(() => _error = errorText(e));
    });
  }

  Future<void> _connect(DiscoveredDevice d) async {
    setState(() {
      _connecting = d.id;
      _error = null;
    });
    await _scan?.cancel();
    try {
      await Store.i.connect(d.id);
      if (!mounted) return;
      await Navigator.push(context, MaterialPageRoute<void>(builder: (_) => const CampaignScreen()));
    } catch (e) {
      if (mounted) setState(() => _error = 'Could not connect. ${errorText(e)}');
    }
    await Store.i.disconnect(); // the board advertises again only when nobody is connected
    if (!mounted) return;
    setState(() => _connecting = null);
    _startScan();
  }

  @override
  void dispose() {
    _phone?.cancel();
    _scan?.cancel();
    super.dispose();
  }

  String get _hint => switch (_phoneStatus) {
        BleStatus.unsupported => 'This phone has no Bluetooth Low Energy.',
        BleStatus.unauthorized =>
          'HardFuzz may not use Bluetooth. Allow it in the phone\'s settings, then press Retry.',
        BleStatus.poweredOff => 'Bluetooth is off.',
        BleStatus.locationServicesDisabled =>
          'Turn on location: this Android version needs it to find Bluetooth devices.',
        BleStatus.unknown || BleStatus.ready => 'Scanning for HardFuzz…',
      };

  @override
  Widget build(BuildContext context) {
    final error = _error;
    return Scaffold(
      appBar: AppBar(
        title: const Text('HardFuzz: connect'),
        actions: [TextButton(onPressed: _connecting == null ? _begin : null, child: const Text('Retry'))],
      ),
      body: ListView(children: [
        if (error != null)
          ListTile(
            leading: Icon(Icons.error_outline, color: Theme.of(context).colorScheme.error),
            title: Text(error),
          ),
        if (_devices.isEmpty) ListTile(leading: const Icon(Icons.bluetooth_searching), title: Text(_hint)),
        for (final d in _devices.values)
          ListTile(
            leading: const Icon(Icons.bluetooth),
            title: Text(d.name.isEmpty ? 'HardFuzz' : d.name),
            subtitle: Text(d.id),
            trailing: _connecting == d.id
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.chevron_right),
            onTap: _connecting == null ? () => _connect(d) : null,
          ),
      ]),
    );
  }
}
