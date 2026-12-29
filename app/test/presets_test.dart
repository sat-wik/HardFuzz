// The presets inject the same faults as the campaigns of the PC tool.
import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:hardfuzz_app/presets.dart';

void main() {
  const files = ['multi.json', 'spi_sweep.json', 'can.json'];

  test('every preset has a campaign file', () => expect(presets.length, files.length));

  for (final (i, file) in files.indexed) {
    test(file, () {
      final host = jsonDecode(File('../host/campaigns/$file').readAsStringSync()) as Map<String, dynamic>;
      final app = jsonDecode(presets[i].toJsonString()) as Map<String, dynamic>;
      expect(app['faults'], host['faults']);
      expect(app['standard'], host['standard']);
    });
  }
}
