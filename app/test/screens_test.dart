// The screens at the size of a small phone. An overflow or an exception fails the test.
import 'package:flutter_test/flutter_test.dart';
import 'package:hardfuzz_app/models.dart';
import 'package:hardfuzz_app/presets.dart';
import 'package:hardfuzz_app/screens/campaign_screen.dart';
import 'package:hardfuzz_app/screens/report_screen.dart';
import 'package:hardfuzz_app/screens/run_screen.dart';
import 'package:hardfuzz_app/store.dart';
import 'package:material_ui/material_ui.dart';

const _notRun = 'test did not run: no answer from the DUT; VREF 0.0 V (too low, does the target supply it?)';

Future<void> _show(WidgetTester tester, Widget screen) async {
  tester.view.physicalSize = const Size(360, 640);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: screen));
}

void main() {
  testWidgets('campaign screen, connected and not', (tester) async {
    Store.i.connected = true;
    Store.i.deviceInfo = 'HardFuzz v2  fw 0.1  proto:spi,i2c,can  FPGA ready  VREF 3.2 V';
    await _show(tester, const CampaignScreen());
    expect(find.textContaining('VREF 3.2 V'), findsOneWidget);
    await tester.tap(find.text('CAN frame corruption'));
    await tester.pump();

    await Store.i.disconnect();
    await tester.pump();
    expect(find.textContaining('Connection lost'), findsOneWidget);
    expect(tester.widget<ButtonStyleButton>(find.bySubtype<FilledButton>()).onPressed, isNull);
  });

  testWidgets('a running campaign cannot be left, a lost one leads to an incomplete report', (tester) async {
    final run = Store.i.run = Run(presets.first)
      ..results.add(const FaultResult('SPI-f5-b3', true, true, 'FLIP bit 3'))
      ..results.add(const FaultResult('I2C-b2-timeout', false, false, _notRun))
      ..onStatus(const CampaignStatus(RunState.running, 2, 7, 'SPI-f2-b7'));
    await _show(tester, const Scaffold());
    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    navigator.push(MaterialPageRoute<void>(builder: (_) => const RunScreen()));
    await tester.pumpAndSettle();
    expect(find.textContaining('Running 3 of 7'), findsOneWidget);
    expect(find.text('NOT RUN'), findsOneWidget);
    expect(find.text('View report'), findsNothing);

    await navigator.maybePop();
    await tester.pumpAndSettle();
    expect(find.textContaining('Press Stop first').hitTestable(), findsOneWidget);
    expect(find.text('Stop').hitTestable(), findsOneWidget, reason: 'the message must not cover it');

    await Store.i.disconnect();
    await tester.pumpAndSettle();
    expect(run.connectionLost, true);
    await tester.tap(find.text('View report'));
    await tester.pumpAndSettle();
    expect(find.text('INCOMPLETE: the connection was lost; 6 of 7 tests did not run.'), findsOneWidget);
  });

  testWidgets('report of a complete run', (tester) async {
    final run = Run(presets.first);
    for (final f in run.campaign.faults) {
      run.results.add(FaultResult(f.id, f.expect == 'detected', true, 'ok'));
    }
    run.onStatus(const CampaignStatus(RunState.done, 7, 7, ''));
    await _show(tester, ReportScreen(run: run));
    expect(find.text('PASS'), findsNWidgets(7));
    expect(find.textContaining('INCOMPLETE'), findsNothing);
  });
}
