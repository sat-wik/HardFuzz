import 'package:flutter_test/flutter_test.dart';
import 'package:hardfuzz_app/models.dart';
import 'package:hardfuzz_app/presets.dart';
import 'package:hardfuzz_app/report.dart';

const _campaign = Campaign('c', 't', 's', [
  Fault('a', 'spi', 5, 3, requirement: 'R1'),
  Fault('b', 'i2c', 2, 60000),
  Fault('b', 'can', 19, 1, expect: 'tolerated'),
]);

FaultResult _pass(String id) => FaultResult(id, true, true, 'seen');

Run _run(List<FaultResult> results, RunState end) => Run(_campaign)
  ..results.addAll(results)
  ..onStatus(CampaignStatus(end, results.length, 3, ''));

void main() {
  test('a complete run has no warning', () {
    final r = Report(_run([_pass('a'), _pass('b'), const FaultResult('b', false, false, 'missed')], RunState.done));
    expect([for (final row in r.rows) row.verdict], [Verdict.pass, Verdict.pass, Verdict.fail]);
    expect(r.warning, '');
    expect(Report.cells(r.rows[0]), ['a', 'R1', 'spi frame 5, bit 3', 'detected', 'detected', 'seen', 'PASS']);
    expect(Report.cells(r.rows[2])[4], 'not detected');
  });

  test('a test that did not run is neither passed, failed nor "not detected"', () {
    final r = Report(_run(
        [_pass('a'), const FaultResult('b', false, false, 'test did not run: no answer from the DUT'), _pass('b')],
        RunState.done));
    expect(r.rows[1].verdict, Verdict.notRun);
    expect(r.rows[1].observed, '');
    expect((r.count(Verdict.pass), r.count(Verdict.fail), r.count(Verdict.notRun)), (2, 0, 1));
    expect(r.warning, 'INCOMPLETE: 1 of 3 tests did not run.');
  });

  test('a stopped or lost run lists what is missing', () {
    final stopped = Report(_run([_pass('a')], RunState.stopped));
    expect(stopped.rows.length, 3);
    expect(stopped.rows[2].detail, 'no result received');
    expect(stopped.warning, 'INCOMPLETE: the campaign was stopped early; 2 of 3 tests did not run.');
    final lost = Report(Run(_campaign)..onDisconnected());
    expect(lost.warning, 'INCOMPLETE: the connection was lost; 3 of 3 tests did not run.');
  });

  test('a result for no planned test is reported', () {
    final r = Report(_run([_pass('a'), _pass('b'), _pass('b'), _pass('x')], RunState.done));
    expect(r.warning, contains('unknown tests arrived (x)'));
  });

  test('PDF of the longest preset, with characters that its font lacks', () async {
    final sweep = presets.reduce((a, b) => a.faults.length > b.faults.length ? a : b);
    final run = Run(sweep)..results.add(FaultResult(sweep.faults.first.id, true, true, 'ok → 漢 \n${'x' * 150}'));
    final bytes = await Report(run).toPdf();
    expect(String.fromCharCodes(bytes.take(5)), '%PDF-');
  });
}
