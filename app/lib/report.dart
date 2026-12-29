// report.dart — the IEC 61508 / ISO 26262 evidence report, on screen and as a PDF.
//
// The rows come from the campaign, not from the results: a test without a result has to show up
// as NOT RUN. It must neither disappear nor count as "fault not detected".
import 'dart:typed_data';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'models.dart';

enum Verdict {
  pass('PASS'),
  fail('FAIL'),
  notRun('NOT RUN');

  final String text;
  const Verdict(this.text);
}

class ReportRow {
  final Fault fault;
  final FaultResult? result; // null: none arrived
  const ReportRow(this.fault, this.result);

  static Verdict verdictOf(FaultResult? r) {
    if (r == null || !r.ran) return Verdict.notRun;
    return r.pass ? Verdict.pass : Verdict.fail;
  }

  Verdict get verdict => verdictOf(result);

  String get observed => verdict == Verdict.notRun
      ? ''
      : result!.observed
          ? 'detected'
          : 'not detected';

  String get detail => result?.detail ?? 'no result received';
}

class Report {
  final Run run;
  final List<ReportRow> rows;
  final List<FaultResult> unexpected; // results for no fault of this campaign

  Report._(this.run, this.rows, this.unexpected);

  factory Report(Run run) {
    final left = [...run.results];
    final rows = [
      for (final f in run.campaign.faults)
        ReportRow(f, _take(left, f.id)),
    ];
    return Report._(run, rows, left);
  }

  static FaultResult? _take(List<FaultResult> from, String id) {
    final i = from.indexWhere((r) => r.id == id);
    return i < 0 ? null : from.removeAt(i);
  }

  int count(Verdict v) => rows.where((r) => r.verdict == v).length;

  /// Empty only if every planned test ran.
  String get warning {
    final notRun = count(Verdict.notRun);
    final why = [
      if (run.active) 'the campaign is still running',
      if (run.connectionLost) 'the connection was lost',
      if (run.status.state == RunState.stopped) 'the campaign was stopped early',
      if (notRun > 0) '$notRun of ${rows.length} tests did not run',
      if (unexpected.isNotEmpty)
        'results for unknown tests arrived (${unexpected.map((r) => r.id).join(', ')})',
    ];
    return why.isEmpty ? '' : 'INCOMPLETE: ${why.join('; ')}.';
  }

  static const headers = ['Scenario', 'Requirement', 'Fault', 'Expect', 'Observed', 'Detail', 'Verdict'];

  static List<String> cells(ReportRow r) => [
        r.fault.id, r.fault.requirement, r.fault.describe(), r.fault.expect, //
        r.observed, r.detail, r.verdict.text,
      ];

  Future<Uint8List> toPdf() {
    const red = PdfColor.fromInt(0xffc0261a), green = PdfColor.fromInt(0xff137a2b);
    const grey = PdfColor.fromInt(0xff666666);
    final small = pw.TextStyle(fontSize: 8);
    final c = run.campaign;
    final doc = pw.Document(title: _latin1(c.name));
    doc.addPage(pw.MultiPage(
      pageFormat: PdfPageFormat.a4.landscape,
      margin: const pw.EdgeInsets.all(36),
      maxPages: 100,
      footer: (context) => pw.Align(
        alignment: pw.Alignment.centerRight,
        child: pw.Text('Page ${context.pageNumber} of ${context.pagesCount}',
            style: small.copyWith(color: grey)),
      ),
      build: (_) => [
        pw.Text(_latin1(c.name), style: pw.TextStyle(fontSize: 20, fontWeight: pw.FontWeight.bold)),
        pw.Text(
            _latin1('Target: ${c.target}   Standard: ${c.standard}   '
                'Started: ${run.started.toIso8601String().split('.').first}'),
            style: small.copyWith(color: grey)),
        pw.SizedBox(height: 10),
        if (warning.isNotEmpty) ...[
          pw.Text(_latin1(warning), style: pw.TextStyle(color: red, fontWeight: pw.FontWeight.bold)),
          pw.SizedBox(height: 10),
        ],
        pw.Text('Planned ${rows.length}   Passed ${count(Verdict.pass)}   '
            'Failed ${count(Verdict.fail)}   Not run ${count(Verdict.notRun)}'),
        pw.SizedBox(height: 10),
        pw.TableHelper.fromTextArray(
          headers: headers,
          data: [
            for (final r in rows) [for (final cell in cells(r)) _latin1(cell)],
          ],
          headerStyle: small.copyWith(fontWeight: pw.FontWeight.bold),
          headerDecoration: const pw.BoxDecoration(color: PdfColor.fromInt(0xfff4f4f4)),
          headerAlignment: pw.Alignment.centerLeft,
          border: pw.TableBorder.all(color: const PdfColor.fromInt(0xffdddddd)),
          cellPadding: const pw.EdgeInsets.all(4),
          cellStyle: small,
          columnWidths: const {5: pw.FlexColumnWidth()},
          textStyleBuilder: (column, _, row) => column != headers.length - 1
              ? null
              : small.copyWith(
                  fontWeight: pw.FontWeight.bold,
                  color: rows[row - 1].verdict == Verdict.pass ? green : red), // row 0: the headers
        ),
        pw.SizedBox(height: 10),
        pw.Text(
            'HardFuzz v2, fault-injection evidence. PASS: the target behaved as the requirement demands '
            '(it caught a fault that must be detected, or rode through one that must be tolerated). '
            'NOT RUN: there is no evidence about the target.',
            style: small.copyWith(color: grey)),
      ],
    ));
    return doc.save();
  }

  /// The PDF's built-in fonts have no other characters.
  static String _latin1(String s) =>
      String.fromCharCodes([for (final r in s.runes) r < 0x20 || r > 0xff ? 0x3f : r]);
}
