Golden fixtures for G1 parser regression tests.

Includes realistic and adversarial logs with ground-truth snapshots:
- simple.log / simple_expected.json: typical young + full sequence
- adversarial.log / adversarial_expected.json: duplicates, out-of-order entries, missing end section, and extreme heap values

Acceptance thresholds:
- Event counts must match exactly
- Pause aggregates (total/avg/max/min) within max(0.5%, 1ms)

Use test/helpers/parser_assertions.py for assertions.
