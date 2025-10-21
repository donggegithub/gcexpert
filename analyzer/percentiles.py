#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unified quantile aggregation utilities with exact and approximate modes.

Overview
- Exact strategy: stores all samples and computes percentiles by sorting.
- Approximate strategy:
  - Preferred: t-digest (if the optional dependency `tdigest` is installed)
  - Fallback: deterministic reservoir sampling + exact percentiles on the sample

Determinism
- Exact strategy is deterministic.
- Approximate strategy is deterministic for a given input order and parameters.
  For the built-in reservoir sampler we use an internal RNG seeded at construction
  time (default fixed seed) to ensure repeatable results across runs.

Extensibility
- New strategies can be added by implementing the QuantileStrategy protocol-like
  interface (add, add_many, quantile, get_percentiles, count, clear) and wiring
  it into QuantileAggregator via the `approx_strategy` parameter.

Percentile semantics
- Percentiles q can be provided either in [0, 100] or [0, 1]. The API accepts
  both. Internally we normalize to [0, 1] for computations where needed.
- Exact strategy uses linear interpolation between order statistics (same as
  numpy.percentile default behavior for evenly-spaced ranks).
- Approximate histogram/bucket semantics (for the reservoir fallback) rely on
  random sampling rather than fixed-width bucketing, so no rounding-to-bucket
  is performed; percentiles are computed from the sampled values directly.

Optional dependency
- To use the t-digest based approximation, install `tdigest`:
    pip install tdigest
  This project treats it as optional; code will gracefully fall back to the
  built-in reservoir approximation when unavailable.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple, Union
import bisect
import math
import random

try:
    import numpy as _np  # type: ignore
except Exception:  # pragma: no cover - numpy is optional but recommended
    _np = None  # type: ignore

# Optional approximate dependency
try:  # pragma: no cover - exercised only when tdigest is installed in the env
    from tdigest import TDigest  # type: ignore
    _TDIGEST_AVAILABLE = True
except Exception:  # no tdigest installed
    TDigest = None  # type: ignore
    _TDIGEST_AVAILABLE = False


Number = Union[int, float]


class QuantileStrategy:
    """Protocol-like base class for quantile strategies."""

    def add(self, value: Number) -> None:
        raise NotImplementedError

    def add_many(self, values: Iterable[Number]) -> None:
        for v in values:
            self.add(v)

    def quantile(self, q: float) -> float:
        """Return the q-quantile where q is in [0, 1]."""
        raise NotImplementedError

    def get_percentiles(self, qs: Sequence[float]) -> List[float]:
        return [self.quantile(q) for q in qs]

    @property
    def count(self) -> int:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError


class ExactQuantileStrategy(QuantileStrategy):
    """Exact strategy: keep all data and compute percentiles by sorting.

    Uses linear interpolation between neighboring order statistics similar to
    numpy.percentile with the default interpolation mode.
    """

    def __init__(self) -> None:
        self._data: List[float] = []
        self._sorted: bool = False

    def add(self, value: Number) -> None:
        self._data.append(float(value))
        self._sorted = False

    def add_many(self, values: Iterable[Number]) -> None:
        self._data.extend(float(v) for v in values)
        self._sorted = False

    def _ensure_sorted(self) -> None:
        if not self._sorted:
            self._data.sort()
            self._sorted = True

    @staticmethod
    def _interp(sorted_data: Sequence[float], q01: float) -> float:
        if not sorted_data:
            return 0.0
        n = len(sorted_data)
        if n == 1:
            return sorted_data[0]
        # position in [0, n-1]
        k = (n - 1) * q01
        lower = int(math.floor(k))
        upper = int(math.ceil(k))
        if lower == upper:
            return sorted_data[lower]
        d = k - lower
        return sorted_data[lower] * (1 - d) + sorted_data[upper] * d

    def quantile(self, q: float) -> float:
        q01 = _normalize_q(q)
        self._ensure_sorted()
        return self._interp(self._data, q01)

    def get_percentiles(self, qs: Sequence[float]) -> List[float]:
        self._ensure_sorted()
        return [self._interp(self._data, _normalize_q(q)) for q in qs]

    @property
    def count(self) -> int:
        return len(self._data)

    def clear(self) -> None:
        self._data.clear()
        self._sorted = False


class TDigestQuantileStrategy(QuantileStrategy):  # pragma: no cover - optional dep
    """Approximate strategy using t-digest if available.

    Parameters
    - compression: controls cluster size/accuracy trade-off (typical 100-1000)
    - use_quantile_api: if True, use digest.quantile(q in [0,1]); if False,
      try digest.percentile(p in [0,100]).
    """

    def __init__(self, compression: int = 500, seed: Optional[int] = None) -> None:
        if not _TDIGEST_AVAILABLE:
            raise RuntimeError("tdigest is not available")
        # TDigest doesn't use randomness internally for computation; seed kept
        # for API symmetry and potential future use.
        self._digest = TDigest(delta=compression) if _has_kwarg(TDigest, "delta") else TDigest()
        self._compression = compression
        self._seed = seed

    def add(self, value: Number) -> None:
        self._digest.update(float(value))

    def add_many(self, values: Iterable[Number]) -> None:
        # Many implementations accept an iterable directly for efficiency
        try:
            self._digest.update([float(v) for v in values])
        except Exception:
            for v in values:
                self._digest.update(float(v))

    def quantile(self, q: float) -> float:
        q01 = _normalize_q(q)
        # Prefer quantile api if present
        if hasattr(self._digest, "quantile"):
            return float(self._digest.quantile(q01))
        # fallback to percentile in [0, 100]
        if hasattr(self._digest, "percentile"):
            return float(self._digest.percentile(q01 * 100.0))
        raise RuntimeError("Unsupported TDigest API")

    @property
    def count(self) -> int:
        # try to read size if exposed, otherwise keep a local counter if needed
        if hasattr(self._digest, "size"):
            try:
                return int(self._digest.size())  # pytdigest
            except Exception:
                pass
        if hasattr(self._digest, "n"):
            try:
                return int(self._digest.n)  # python-tdigest
            except Exception:
                pass
        # cannot infer, return 0
        return 0

    def clear(self) -> None:
        # Recreate digest to ensure it is empty
        self._digest = TDigest(delta=self._compression) if _has_kwarg(TDigest, "delta") else TDigest()


class ReservoirApproxQuantileStrategy(QuantileStrategy):
    """Deterministic approximate strategy using reservoir sampling.

    Keeps up to `reservoir_size` samples using Vitter's Algorithm R with a
    user-provided or fixed RNG seed to ensure deterministic behavior.
    Quantiles are computed exactly on the maintained sample.
    """

    def __init__(self, reservoir_size: int = 4096, seed: int = 12345) -> None:
        if reservoir_size <= 0:
            raise ValueError("reservoir_size must be positive")
        self._reservoir: List[float] = []
        self._n_seen: int = 0
        self._reservoir_size = int(reservoir_size)
        self._rng = random.Random(seed)
        self._sorted: bool = False

    def add(self, value: Number) -> None:
        x = float(value)
        self._n_seen += 1
        if len(self._reservoir) < self._reservoir_size:
            self._reservoir.append(x)
            self._sorted = False
            return
        # choose index to replace
        j = self._rng.randrange(0, self._n_seen)
        if j < self._reservoir_size:
            self._reservoir[j] = x
            self._sorted = False

    def add_many(self, values: Iterable[Number]) -> None:
        for v in values:
            self.add(v)

    def _ensure_sorted(self) -> None:
        if not self._sorted:
            self._reservoir.sort()
            self._sorted = True

    def quantile(self, q: float) -> float:
        if not self._reservoir:
            return 0.0
        q01 = _normalize_q(q)
        self._ensure_sorted()
        return ExactQuantileStrategy._interp(self._reservoir, q01)

    def get_percentiles(self, qs: Sequence[float]) -> List[float]:
        self._ensure_sorted()
        return [ExactQuantileStrategy._interp(self._reservoir, _normalize_q(q)) for q in qs]

    @property
    def count(self) -> int:
        return self._n_seen

    def clear(self) -> None:
        self._reservoir.clear()
        self._n_seen = 0
        self._sorted = False


@dataclass
class QuantileAggregator:
    """Unified quantile aggregator with exact or approximate strategy.

    Parameters
    - mode: 'exact' or 'approximate'
    - approx_strategy: 'auto', 'tdigest', or 'reservoir'
    - approx_params: parameters forwarded to the chosen approximate strategy.
      For 'tdigest', accepts {'compression': int}.
      For 'reservoir', accepts {'reservoir_size': int, 'seed': int}.

    Example
    >>> q = QuantileAggregator(mode='approximate', approx_strategy='auto')
    >>> q.add_many([1, 2, 3, 4, 100])
    >>> q.get_percentiles([0.5, 0.9, 0.99])
    [3.0, 4.0, ~100.0]
    """

    mode: str = "exact"
    approx_strategy: str = "auto"
    approx_params: Optional[dict] = None

    def __post_init__(self) -> None:
        self._strategy: QuantileStrategy
        if self.mode not in ("exact", "approximate"):
            raise ValueError("mode must be 'exact' or 'approximate'")
        if self.mode == "exact":
            self._strategy = ExactQuantileStrategy()
        else:
            self._strategy = self._init_approx_strategy(self.approx_strategy, self.approx_params or {})

    @staticmethod
    def _init_approx_strategy(strategy: str, params: dict) -> QuantileStrategy:
        st = (strategy or "auto").lower()
        if st == "tdigest":
            if not _TDIGEST_AVAILABLE:
                # Fall back to reservoir if tdigest isn't available
                return ReservoirApproxQuantileStrategy(**_reservoir_params(params))
            compression = int(params.get("compression", 500))
            seed = params.get("seed")
            return TDigestQuantileStrategy(compression=compression, seed=seed)
        if st == "reservoir":
            return ReservoirApproxQuantileStrategy(**_reservoir_params(params))
        # auto selection: prefer tdigest, else reservoir
        if _TDIGEST_AVAILABLE:
            compression = int(params.get("compression", 500))
            seed = params.get("seed")
            return TDigestQuantileStrategy(compression=compression, seed=seed)
        return ReservoirApproxQuantileStrategy(**_reservoir_params(params))

    def add(self, value: Number) -> None:
        self._strategy.add(value)

    def add_many(self, values: Iterable[Number]) -> None:
        self._strategy.add_many(values)

    def quantile(self, q: float) -> float:
        return float(self._strategy.quantile(q))

    def get_percentiles(self, qs: Sequence[float]) -> List[float]:
        return [float(x) for x in self._strategy.get_percentiles(qs)]

    @property
    def count(self) -> int:
        return self._strategy.count

    @property
    def approx_available(self) -> bool:
        """Whether a high-fidelity external approximate strategy is available.

        True means tdigest is available and would be used if approx_strategy is
        'auto' or 'tdigest'. If False, the aggregator falls back to the built-in
        reservoir approximation when mode='approximate'.
        """
        return _TDIGEST_AVAILABLE

    def clear(self) -> None:
        self._strategy.clear()


# Utility helpers

def _normalize_q(q: float) -> float:
    """Normalize q to [0, 1]. Accepts q in [0, 100] or [0, 1]."""
    if q is None:
        raise ValueError("q must be a number")
    if q > 1.0:
        # assume [0, 100]
        q01 = float(q) / 100.0
    else:
        q01 = float(q)
    # clamp to [0, 1]
    if q01 < 0.0:
        q01 = 0.0
    elif q01 > 1.0:
        q01 = 1.0
    return q01


def _reservoir_params(params: dict) -> dict:
    return {
        "reservoir_size": int(params.get("reservoir_size", 4096)),
        "seed": int(params.get("seed", 12345)),
    }


def _has_kwarg(cls, name: str) -> bool:  # pragma: no cover - helper for optional dep
    try:
        import inspect
        sig = inspect.signature(cls)
        return name in sig.parameters
    except Exception:
        return False
