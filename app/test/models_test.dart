// The bytes come from firmware/esp32/main/ble_protocol.hpp; firmware/esp32/test/ checks that side.
import 'package:flutter_test/flutter_test.dart';
import 'package:hardfuzz_app/models.dart';

void main() {
  test('Status', () {
    final s = CampaignStatus.decode([1, 0x02, 0x01, 0x2c, 0x01, ...'SPI-f5'.codeUnits]);
    expect((s.state, s.done, s.total, s.currentId), (RunState.running, 258, 300, 'SPI-f5'));
    expect(s.ended, false);
    expect(CampaignStatus.decode([2, 7, 0, 7, 0]).state, RunState.done);
    expect(CampaignStatus.decode([3, 2, 0, 7, 0]).state, RunState.stopped);
    expect(CampaignStatus.decode([9, 7, 0, 7, 0]).state, RunState.stopped, reason: 'unknown is not done');
    expect(CampaignStatus.decode([]).state, RunState.idle);
  });

  test('Result', () {
    final r = FaultResult.decode([1, 1, ...'S1'.codeUnits, 0, ...'FLIP bit 3'.codeUnits]);
    expect((r.id, r.observed, r.pass, r.detail, r.ran), ('S1', true, true, 'FLIP bit 3', true));
    final none = FaultResult.decode([0, 0, ...'S2'.codeUnits, 0, ...'test did not run: no answer from the DUT'.codeUnits]);
    expect((none.pass, none.ran), (false, false));
    final cut = FaultResult.decode([0, 1, ...'S3'.codeUnits]);
    expect((cut.id, cut.detail), ('S3', ''));
  });

  test('a run ends once, and a lost connection ends it', () {
    const c = Campaign('c', 't', 's', [Fault('a', 'spi', 1, 1)]);
    const done = CampaignStatus(RunState.done, 1, 1, '');
    final lost = Run(c)..onDisconnected();
    expect((lost.active, lost.connectionLost), (false, true));
    lost.onStatus(done);
    expect(lost.status.state, RunState.running);

    final run = Run(c)..onStatus(const CampaignStatus(RunState.idle, 0, 0, 'armed'));
    expect(run.active, true);
    run.onStatus(done);
    expect(run.active, false);
    run.onDisconnected();
    expect(run.connectionLost, false, reason: 'it was already complete');
  });

  test('a refusal is readable on both phones, other errors stay as they are', () {
    const busy = 'The board is busy with another campaign.';
    expect(errorText('GATT exception from MAC address=XX:XX:XX:XX:XX:XX, status 153 (UNKNOWN), type X. (Look up status 0x99 here)'), busy);
    expect(errorText('Error Domain=CBATTErrorDomain Code=153 "Unknown ATT error."'), busy);
    expect(errorText('PlatformException(CBATTErrorDomain:157, Unknown ATT error., {}, null)'),
        'The board does not know this command.');
    expect(errorText('GATT exception, status 133 (GATT_ERROR)'), 'GATT exception, status 133 (GATT_ERROR)');
  });
}
