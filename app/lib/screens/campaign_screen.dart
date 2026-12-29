// campaign_screen.dart — pick a campaign and push it to the board.
import 'package:material_ui/material_ui.dart';
import '../models.dart';
import '../presets.dart';
import '../store.dart';
import 'run_screen.dart';

class CampaignScreen extends StatefulWidget {
  const CampaignScreen({super.key});
  @override
  State<CampaignScreen> createState() => _CampaignScreenState();
}

class _CampaignScreenState extends State<CampaignScreen> {
  Campaign _selected = presets.first;
  bool _busy = false;

  Future<void> _try(Future<void> Function() action) async {
    setState(() => _busy = true);
    try {
      await action();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Failed: ${errorText(e)}')));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pushAndRun() async {
    await Store.i.pushAndStart(_selected);
    if (!mounted) return;
    await Navigator.push(context, MaterialPageRoute<void>(builder: (_) => const RunScreen()));
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Store.i,
      builder: (context, _) {
        final ready = Store.i.connected && !_busy;
        // leaving in the middle of a push would cut the connection under it
        return PopScope<Object?>(
          canPop: !_busy || !Store.i.connected,
          child: Scaffold(
            appBar: AppBar(title: const Text('Campaign')),
            body: Column(children: [
              ListTile(
                leading: const Icon(Icons.memory),
                title: Text(Store.i.connected ? Store.i.deviceInfo : 'Connection lost. Go back to connect again.',
                    style: Theme.of(context).textTheme.bodySmall),
                trailing: IconButton(
                  tooltip: 'Read again',
                  icon: const Icon(Icons.refresh),
                  onPressed: ready ? () => _try(Store.i.refreshInfo) : null,
                ),
              ),
              const Divider(height: 1),
              Expanded(
                child: ListView(children: [
                  for (final c in presets)
                    ListTile(
                      selected: c == _selected,
                      leading: Icon(c == _selected ? Icons.radio_button_checked : Icons.radio_button_unchecked),
                      title: Text(c.name),
                      subtitle: Text('${c.target} · ${c.standard} · ${c.faults.length} faults'),
                      onTap: _busy ? null : () => setState(() => _selected = c),
                    ),
                ]),
              ),
            ]),
            bottomNavigationBar: SafeArea(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: FilledButton.icon(
                  onPressed: ready ? () => _try(_pushAndRun) : null,
                  icon: _busy
                      ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.play_arrow),
                  label: const Text('Push & Run'),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
