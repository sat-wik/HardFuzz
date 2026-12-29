// report_screen.dart — evidence summary + traceability table + PDF export.
import 'package:material_ui/material_ui.dart';
import 'package:printing/printing.dart';
import '../models.dart';
import '../report.dart';
import '../store.dart';
import 'run_screen.dart' show verdictColor;

class ReportScreen extends StatelessWidget {
  final Run run;
  const ReportScreen({super.key, required this.run});

  Future<void> _exportPdf(BuildContext context) async {
    try {
      await Printing.sharePdf(
          bytes: await Report(run).toPdf(), filename: 'hardfuzz-${run.started.millisecondsSinceEpoch}.pdf');
    } catch (e) {
      if (!context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Export failed: $e')));
    }
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return ListenableBuilder(
      listenable: Store.i, // the last result can arrive after the status that ends the run
      builder: (context, _) {
        final report = Report(run);
        return Scaffold(
          appBar: AppBar(title: const Text('Report')),
          body: ListView(children: [
            Padding(
              padding: const EdgeInsets.all(16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(run.campaign.name, style: text.titleLarge),
                Text('${run.campaign.target} · ${run.campaign.standard}', style: text.bodySmall),
                if (report.warning.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: Text(report.warning,
                        style: TextStyle(color: verdictColor(Verdict.fail), fontWeight: FontWeight.bold)),
                  ),
                const SizedBox(height: 16),
                Wrap(spacing: 28, children: [
                  _kpi(text, 'Planned', report.rows.length, null),
                  _kpi(text, 'Passed', report.count(Verdict.pass), verdictColor(Verdict.pass)),
                  _kpi(text, 'Failed', report.count(Verdict.fail), verdictColor(Verdict.fail)),
                  _kpi(text, 'Not run', report.count(Verdict.notRun), verdictColor(Verdict.notRun)),
                ]),
              ]),
            ),
            const Divider(height: 1),
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: DataTable(
                columns: [for (final h in Report.headers) DataColumn(label: Text(h))],
                rows: [
                  for (final r in report.rows)
                    DataRow(cells: [
                      for (final (i, cell) in Report.cells(r).indexed)
                        DataCell(Text(cell,
                            style: i == Report.headers.length - 1
                                ? TextStyle(color: verdictColor(r.verdict), fontWeight: FontWeight.bold)
                                : null)),
                    ]),
                ],
              ),
            ),
            const SizedBox(height: 88), // room for the button
          ]),
          floatingActionButton: FloatingActionButton.extended(
            onPressed: () => _exportPdf(context),
            icon: const Icon(Icons.picture_as_pdf),
            label: const Text('Export PDF'),
          ),
        );
      },
    );
  }

  Widget _kpi(TextTheme text, String label, int value, Color? color) {
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(label, style: text.bodySmall),
      Text('$value', style: text.headlineSmall?.copyWith(color: color, fontWeight: FontWeight.bold)),
    ]);
  }
}
