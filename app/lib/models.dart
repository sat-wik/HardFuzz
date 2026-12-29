// models.dart — campaigns, the notification decoders, and what the phone knows about a run.
//
// The decoders MUST match the firmware's byte layout in firmware/esp32/main/ble_protocol.hpp
// (encode_status / encode_result). No Flutter in here, so test/ covers it without a phone.
import 'dart:convert';

/// `stopped` ended early: after STOP, or because the board ran out of memory.
enum RunState { idle, running, done, stopped }

/// Status notification: [state:1][done:u16le][total:u16le][id:utf8...]
class CampaignStatus {
  final RunState state;
  final int done;
  final int total;
  final String currentId;
  const CampaignStatus(this.state, this.done, this.total, this.currentId);

  factory CampaignStatus.decode(List<int> b) {
    final s = b.isNotEmpty ? b[0] : 0;
    final done = b.length > 2 ? b[1] | (b[2] << 8) : 0;
    final total = b.length > 4 ? b[3] | (b[4] << 8) : 0;
    final id = b.length > 5 ? utf8.decode(b.sublist(5), allowMalformed: true) : '';
    // a state this app does not know must not pass for "done"
    return CampaignStatus(
        s < RunState.values.length ? RunState.values[s] : RunState.stopped, done, total, id);
  }

  bool get ended => state == RunState.done || state == RunState.stopped;
}

/// Result notification: [observed:1][pass:1] "id\0detail"
class FaultResult {
  final String id;
  final bool observed; // did the DUT catch/handle the injected fault?
  final bool pass; // did that match the campaign's expectation?
  final String detail; // e.g. "FLIP bit 3" / "I2C timeout"
  const FaultResult(this.id, this.observed, this.pass, this.detail);

  factory FaultResult.decode(List<int> b) {
    final observed = b.isNotEmpty && b[0] != 0;
    final pass = b.length > 1 && b[1] != 0;
    final rest = b.length > 2 ? b.sublist(2) : const <int>[];
    final z = rest.indexOf(0);
    final id = utf8.decode(z >= 0 ? rest.sublist(0, z) : rest, allowMalformed: true);
    final detail = (z >= 0 && z + 1 < rest.length)
        ? utf8.decode(rest.sublist(z + 1), allowMalformed: true)
        : '';
    return FaultResult(id, observed, pass, detail);
  }

  /// False if nothing was injected or the target did not answer (host/include/hardfuzz/campaign.hpp
  /// and dut_serial.hpp). `observed` then says nothing about the target.
  bool get ran => !detail.startsWith('test did not run');
}

/// A fault the app sends inside a campaign (matches host/campaigns/*.json).
class Fault {
  final String id;
  final String protocol; // "spi" | "i2c" | "can"
  final int a; // frame / byte / bit
  final int b; // bit / stretch_cycles / width
  final String expect; // "detected" | "tolerated"
  final String requirement; // IEC 61508 / ISO 26262 tag
  const Fault(this.id, this.protocol, this.a, this.b,
      {this.expect = 'detected', this.requirement = ''});

  static const _params = {
    'spi': ('frame', 'bit'),
    'i2c': ('byte', 'stretch_cycles'),
    'can': ('bit', 'width'),
  };

  Map<String, dynamic> toJson() {
    final (nameA, nameB) = _params[protocol]!;
    return {
      'id': id,
      'protocol': protocol,
      nameA: a,
      nameB: b,
      'expect': expect,
      'requirement': requirement,
    };
  }

  /// For people, e.g. "spi frame 5, bit 3".
  String describe() {
    final (nameA, nameB) = _params[protocol]!;
    return '$protocol $nameA $a, $nameB $b'.replaceAll('_', ' ');
  }
}

class Campaign {
  final String name;
  final String target;
  final String standard; // e.g. "IEC 61508"
  final List<Fault> faults;
  const Campaign(this.name, this.target, this.standard, this.faults);

  String toJsonString() => jsonEncode({
        'name': name,
        'target': target,
        'standard': standard,
        'faults': faults.map((f) => f.toJson()).toList(),
      });
}

/// One run of a campaign on the board, as far as the phone has seen it.
class Run {
  final Campaign campaign;
  final DateTime started;
  final List<FaultResult> results = [];
  CampaignStatus status;
  bool connectionLost = false; // the board then stops the campaign by itself

  Run(this.campaign, {DateTime? started})
      : started = started ?? DateTime.now(),
        status = CampaignStatus(RunState.running, 0, campaign.faults.length, '');

  bool get active => !status.ended && !connectionLost;

  /// Idle is about a manual arm, not about this run.
  void onStatus(CampaignStatus s) {
    if (s.state != RunState.idle && active) status = s;
  }

  void onDisconnected() {
    if (active) connectionLost = true;
  }
}

/// What to show for a failed Bluetooth operation. The board refuses a write with ATT error 0x99
/// to 0x9D (firmware/esp32/main/ble_protocol.hpp). iOS and Android put that number, in decimal,
/// into different texts.
String errorText(Object error) {
  const refusals = {
    0x99: 'The board is busy with another campaign.',
    0x9A: 'The board has no campaign to start.',
    0x9B: 'The board did not accept the campaign: it is damaged, empty, or has a fault that cannot be injected.',
    0x9C: 'The campaign is too long for the board.',
    0x9D: 'The board does not know this command.',
  };
  final m = RegExp(r'(?:status |Code=|CBATTErrorDomain:)(\d+)').firstMatch('$error');
  return refusals[int.tryParse(m?.group(1) ?? '')] ?? '$error';
}
