# Quantile Aggregator (Exact and Approximate)

This module provides a unified, deterministic interface for computing percentiles, with two modes:

- Exact: stores all samples and computes percentiles by sorting with linear interpolation.
- Approximate: supports a high-fidelity t-digest implementation (optional dependency) and a built-in deterministic reservoir-sampling fallback that works in any environment.

## Usage

```python
from analyzer.percentiles import QuantileAggregator

# Exact mode
q = QuantileAggregator(mode='exact')
q.add_many([1, 2, 3, 4, 100])
print(q.get_percentiles([50, 90, 95, 99]))

# Approximate (auto-select)
qa = QuantileAggregator(mode='approximate', approx_strategy='auto')
qa.add_many([1, 2, 3, 4, 100])
print(qa.get_percentiles([0.5, 0.9, 0.95, 0.99]))
```

Both percentile specifications are accepted: values in [0, 1] or [0, 100].

## Strategy selection

- approx_strategy="auto" (default for approximate mode)
  - If the optional dependency `tdigest` is installed, use t-digest (high fidelity, streaming, low memory).
  - Otherwise, fall back to deterministic reservoir sampling (fixed memory footprint, good accuracy for large streams).
- approx_strategy="tdigest": force t-digest (raises if not installed).
- approx_strategy="reservoir": force the built-in reservoir sampler.

### Parameters

- t-digest: `compression` (int, default 500) controls accuracy vs. memory; higher increases accuracy.
- reservoir: `reservoir_size` (int, default 4096) and `seed` (int, default 12345) control sampling capacity and determinism.

## Determinism guarantees

- Exact mode is fully deterministic.
- Approximate mode:
  - t-digest: deterministic for a given insertion order and parameter set.
  - reservoir: deterministic for a given insertion order, reservoir size, and RNG seed (defaults to a fixed seed).

## Rounding and bucket semantics

- Exact mode uses linear interpolation between adjacent order statistics (similar to NumPy's default percentile interpolation for evenly spaced ranks).
- Approximate reservoir mode does not rely on fixed-width buckets; it computes percentiles exactly on the maintained sample. This avoids bucket rounding artifacts but introduces sampling error bounded by the reservoir size. Larger reservoirs reduce error.

## Installing optional dependencies

The approximate t-digest strategy is optional. To enable it:

```bash
pip install tdigest
```

If `tdigest` is not installed, the module continues to function using the built-in reservoir approximation.

## Extending with new strategies

To add a new approximation method (e.g., HDR Histogram):

1. Implement the following methods on a new strategy class:
   - add(value), add_many(values)
   - quantile(q in [0, 1])
   - get_percentiles(qs)
   - count (property)
   - clear()
2. Wire it into `QuantileAggregator._init_approx_strategy` and document the new option.

## Error expectations (empirical)

When comparing approximate results against exact for typical GC pause distributions:

- Reservoir (size=4096):
  - P50 within ~2%
  - P90/P95 within ~5%
  - P99 within ~10%
  - P99.9 within ~15–20% (long-tailed distributions)
- t-digest (compression≈500): tighter bounds in practice, especially at the tails.

These are guidelines; actual error depends on distribution shape and sample size.
