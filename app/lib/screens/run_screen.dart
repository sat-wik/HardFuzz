// run_screen.dart — live campaign progress + streaming results.
import 'package:material_ui/material_ui.dart';
import '../models.dart';
import '../report.dart';
import '../store.dart';
import 'report_screen.dart';

Color verdictColor(Verdict v) => switch (v) {
      Verdict.pass => Colors.green,
      Verdict.fail => Colors.red,
      Verdict.notRun => Colors.orange,
    };

class RunScreen extends StatefulWidget {
  const RunScreen({super.key});
  @override
  State<RunScreen> createState() => _RunScreenState();
}

class _RunScreenState extends State<RunScreen> {
  final Run _run = Store.i.run!;
  bool _stopping = false;

  Future<void> _stop() async {
    setState(() => _stopping = true);
    try {
      await Store.i.ble.stop(); // the board finishes the test that is running, then reports "stopped"
    } catch (e) {
      if (!mounted) return;
      setState(() => _stopping = false);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Stop failed: ${errorText(e)}')));
    }
  }

  void _stayUntilEnded(bool didPop, Object? _) {
    if (didPop) return;
    ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('The campaign is still running. Press Stop first.')));
  }

  String get _headline {
    final s = _run.status;
    if (_run.connectionLost) return 'Connection lost, run incomplete. The board stops by itself.';
    return switch (s.state) {
      RunState.done => 'Done, ${_run.results.length} results',
      RunState.stopped => 'Stopped early, ${s.done} of ${s.total} tests',
      RunState.idle || RunState.running =>
        '${_stopping ? 'Stopping after' : 'Running'} ${s.done + 1} of ${s.total}   ${s.currentId}',
    };
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Store.i,
      builder: (context, _) {
        final results = _run.results;
        final total = _run.campaign.faults.length;
        return PopScope<Object?>(
          canPop: !_run.active,
          onPopInvokedWithResult: _stayUntilEnded,
          child: Scaffold(
            appBar: AppBar(title: Text(_run.campaign.name)),
            body: Column(children: [
              Padding(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  LinearProgressIndicator(value: results.length / total),
                  const SizedBox(height: 8),
                  Text(_headline),
                ]),
              ),
              const Divider(height: 1),
              Expanded(
                child: ListView.builder(
                  itemCount: results.length,
                  itemBuilder: (_, i) {
                    final r = results[results.length - 1 - i]; // newest first
                    final verdict = ReportRow.verdictOf(r);
                    return ListTile(
                      dense: true,
                      title: Text(r.id),
                      subtitle: Text(r.detail),
                      trailing: Text(verdict.text,
                          style: TextStyle(color: verdictColor(verdict), fontWeight: FontWeight.bold)),
                    );
                  },
                ),
              ),
            ]),
            // here, and not in the body, so that messages do not cover it
            bottomNavigationBar: SafeArea(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: _run.active
                    ? FilledButton.icon(
                        onPressed: _stopping ? null : _stop,
                        icon: const Icon(Icons.stop),
                        label: const Text('Stop'),
                      )
                    : FilledButton.icon(
                        onPressed: () => Navigator.push(
                            context, MaterialPageRoute<void>(builder: (_) => ReportScreen(run: _run))),
                        icon: const Icon(Icons.description),
                        label: const Text('View report'),
                      ),
              ),
            ),
          ),
        );
      },
    );
  }
}
