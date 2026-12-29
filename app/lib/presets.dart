// presets.dart — campaigns built into the app. Their faults are the ones in host/campaigns/, and
// test/presets_test.dart compares the two. The target is the board's own FPGA design.
import 'models.dart';

final presets = <Campaign>[
  const Campaign('Mixed SPI + I2C', 'STM32F446 + hardfuzz_v1_top', 'IEC 61508', [
    Fault('SPI-f5-b3', 'spi', 5, 3, requirement: 'SR-SPI-01'),
    Fault('I2C-b2-timeout', 'i2c', 2, 60000, requirement: 'SR-I2C-01'),
    Fault('SPI-f2-b7', 'spi', 2, 7, requirement: 'SR-SPI-02'),
    Fault('I2C-b1-slow', 'i2c', 1, 6000, requirement: 'SR-I2C-02'),
    Fault('SPI-f7-b0', 'spi', 7, 0, requirement: 'SR-SPI-03'),
    Fault('I2C-b3-tol', 'i2c', 3, 100, expect: 'tolerated', requirement: 'SR-I2C-03'),
    Fault('SPI-f5-b3-dup', 'spi', 5, 3, requirement: 'SR-SPI-01'),
  ]),
  Campaign('SPI bit-flip sweep', 'STM32F446 SPI master + hardfuzz_v1_top', 'IEC 61508', [
    for (var frame = 1; frame <= 8; frame++)
      for (var bit = 0; bit < 8; bit++)
        Fault('SPI-f$frame-b$bit', 'spi', frame, bit, requirement: 'SR-SPI-F$frame'),
    for (final frame in [1, 4, 8])
      Fault('SPI-f$frame-retest', 'spi', frame, 3, requirement: 'SR-SPI-F$frame'),
  ]),
  const Campaign('CAN frame corruption', 'STM32F446 CAN1 to CAN2 + hardfuzz_v1_top', 'IEC 61508', [
    Fault('CAN-baseline', 'can', 13, 1, expect: 'tolerated', requirement: 'SR-CAN-00'),
    Fault('CAN-id', 'can', 5, 1, requirement: 'SR-CAN-01'),
    Fault('CAN-data', 'can', 19, 1, requirement: 'SR-CAN-02'),
    Fault('CAN-data-wide', 'can', 20, 6, requirement: 'SR-CAN-02'),
    Fault('CAN-stuff-bit', 'can', 39, 1, requirement: 'SR-CAN-03'),
    Fault('CAN-crc', 'can', 55, 1, requirement: 'SR-CAN-04'),
    Fault('CAN-crc-delim', 'can', 69, 1, requirement: 'SR-CAN-05'),
    Fault('CAN-ack', 'can', 70, 1, expect: 'tolerated', requirement: 'SR-CAN-06'),
    Fault('CAN-ack-delim', 'can', 71, 1, requirement: 'SR-CAN-05'),
    Fault('CAN-eof', 'can', 74, 1, requirement: 'SR-CAN-05'),
    Fault('CAN-same-value', 'can', 35, 4, expect: 'tolerated', requirement: 'SR-CAN-00'),
    Fault('CAN-data-again', 'can', 19, 1, requirement: 'SR-CAN-02'),
  ]),
];
