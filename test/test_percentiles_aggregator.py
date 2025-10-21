#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for unified quantile aggregator (exact and approximate modes).

We verify:
- API behaves deterministically
- Approximate mode tracks exact mode within reasonable bounds across
  long-tailed, multimodal, and small-sample datasets
- Percentile argument handling ([0, 1] vs [0, 100])
"""
import os
import sys
import math
import statistics

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

import numpy as np
import pytest

from analyzer.percentiles import QuantileAggregator


QUANTILES = [0.50, 0.90, 0.95, 0.99, 0.999]
QUANTILES_PCT = [50, 90, 95, 99, 99.9]


def rel_err(approx: float, exact: float) -> float:
    denom = max(1e-12, abs(exact))
    return abs(approx - exact) / denom


def gen_long_tailed(n: int, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    # lognormal distribution for right tail + a few extreme outliers
    data = rng.lognormal(mean=2.0, sigma=1.5, size=n).astype(float)
    # inject some heavy outliers deterministically
    outliers = np.array([data.max() * f for f in (2, 5, 10)], dtype=float)
    data[: len(outliers)] = outliers
    rng.shuffle(data)
    return data


def gen_multimodal(n: int, seed: int = 4242) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n1 = n // 2
    n2 = n - n1
    a = rng.normal(loc=10.0, scale=2.5, size=n1).astype(float)
    b = rng.normal(loc=100.0, scale=10.0, size=n2).astype(float)
    data = np.concatenate([a, b])
    rng.shuffle(data)
    return data


def test_percentile_argument_handling():
    data = [1, 2, 3, 4, 5]
    q_exact = QuantileAggregator(mode="exact")
    q_exact.add_many(data)

    # q in [0,1]
    p50_a = q_exact.quantile(0.5)
    # q in [0,100]
    p50_b = q_exact.quantile(50)

    assert abs(p50_a - p50_b) < 1e-12


@pytest.mark.parametrize(
    "generator, n, approx_params, tolerances",
    [
        # Long-tailed distribution
        (gen_long_tailed, 20000, {"reservoir_size": 4096, "seed": 123}, {0.50: 0.02, 0.90: 0.05, 0.95: 0.05, 0.99: 0.10, 0.999: 0.20}),
        # Multimodal distribution
        (gen_multimodal, 20000, {"reservoir_size": 4096, "seed": 777}, {0.50: 0.02, 0.90: 0.06, 0.95: 0.07, 0.99: 0.10, 0.999: 0.20}),
    ],
)
def test_exact_vs_approx_reservoir(generator, n, approx_params, tolerances):
    data = generator(n)

    # exact
    q_exact = QuantileAggregator(mode="exact")
    q_exact.add_many(data.tolist())
    exact = q_exact.get_percentiles(QUANTILES)

    # approximate via deterministic reservoir
    q_approx = QuantileAggregator(mode="approximate", approx_strategy="reservoir", approx_params=approx_params)
    q_approx.add_many(data.tolist())
    approx = q_approx.get_percentiles(QUANTILES)

    for q, a, e in zip(QUANTILES, approx, exact):
        tol = tolerances[q]
        assert rel_err(a, e) <= tol, f"q={q}: approx {a}, exact {e}, tol={tol}"


def test_small_sample_behavior():
    data = [3.0, 7.0, 2.0, 5.0, 11.0, 19.0, 23.0]

    q_exact = QuantileAggregator(mode="exact")
    q_exact.add_many(data)

    q_approx = QuantileAggregator(mode="approximate", approx_strategy="reservoir", approx_params={"reservoir_size": 256, "seed": 999})
    q_approx.add_many(data)

    # with reservoir larger than data, results should match exactly
    exact = q_exact.get_percentiles(QUANTILES)
    approx = q_approx.get_percentiles(QUANTILES)

    for a, e in zip(approx, exact):
        assert abs(a - e) < 1e-12


def test_determinism_reproducibility():
    data = gen_multimodal(5000, seed=111)

    q1 = QuantileAggregator(mode="approximate", approx_strategy="reservoir", approx_params={"reservoir_size": 1024, "seed": 12345})
    q1.add_many(data.tolist())
    r1 = q1.get_percentiles(QUANTILES)

    q2 = QuantileAggregator(mode="approximate", approx_strategy="reservoir", approx_params={"reservoir_size": 1024, "seed": 12345})
    q2.add_many(data.tolist())
    r2 = q2.get_percentiles(QUANTILES)

    assert r1 == r2, "Deterministic reservoir should reproduce identical results with same seed"


@pytest.mark.skipif(not QuantileAggregator(mode="approximate").approx_available, reason="tdigest not installed")
def test_tdigest_tracks_exact_when_available():
    # This test runs only if tdigest is available in the environment.
    data = gen_long_tailed(20000, seed=1234)

    q_exact = QuantileAggregator(mode="exact")
    q_exact.add_many(data.tolist())
    exact = q_exact.get_percentiles(QUANTILES)

    q_t = QuantileAggregator(mode="approximate", approx_strategy="tdigest", approx_params={"compression": 500})
    q_t.add_many(data.tolist())
    approx = q_t.get_percentiles(QUANTILES)

    # t-digest is typically very accurate; set tighter tolerances
    tolerances = {0.50: 0.01, 0.90: 0.02, 0.95: 0.03, 0.99: 0.05, 0.999: 0.10}

    for q, a, e in zip(QUANTILES, approx, exact):
        tol = tolerances[q]
        assert rel_err(a, e) <= tol, f"t-digest q={q}: approx {a}, exact {e}, tol={tol}"
