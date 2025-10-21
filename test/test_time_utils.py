#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Time utilities tests for canonical timestamp parsing, normalization, rounding and formatting.
"""

import os
import sys
import math

# Add project root
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from utils.time import parse_jvm_timestamp, round_ts, format_timestamp_iso, ensure_monotonic


class TestTimeUtils:
    def test_parse_iso_with_offset_equivalence(self):
        a = "2025-08-26T15:03:29.583+0800"
        b = "2025-08-26T07:03:29.583+0000"
        ta = parse_jvm_timestamp(a)
        tb = parse_jvm_timestamp(b)
        assert ta is not None and tb is not None
        assert abs(ta - tb) < 1e-6, f"Offsets should normalize to same epoch: {ta} vs {tb}"

    def test_parse_relative_seconds(self):
        s = "1434.841s"
        t = parse_jvm_timestamp(s)
        assert t is not None
        assert abs(t - 1434.841) < 1e-9

    def test_parse_numeric_and_naive_iso(self):
        num = 123.456
        assert abs(parse_jvm_timestamp(num) - 123.456) < 1e-9

        naive = "2025-08-12T10:30:41.852"
        with_tz = "2025-08-12T10:30:41.852+0000"
        tn = parse_jvm_timestamp(naive)
        tz = parse_jvm_timestamp(with_tz)
        assert tn is not None and tz is not None
        assert abs(tn - tz) < 1e-6, "Naive ISO assumed UTC should equal +0000"

    def test_round_ts_deterministic(self):
        # Basic rounding
        assert round_ts(2.49, 1.0, 'round') == 2.0
        assert round_ts(2.5, 1.0, 'round') == 3.0
        assert round_ts(-2.5, 1.0, 'round') == -3.0  # half away from zero
        assert round_ts(2.01, 1.0, 'floor') == 2.0
        assert round_ts(2.01, 1.0, 'ceil') == 3.0

        # Different window
        assert round_ts(12.34, 0.5, 'floor') == 12.0
        assert round_ts(12.34, 0.5, 'round') == 12.5
        assert round_ts(12.34, 0.5, 'ceil') == 12.5

    def test_format_timestamp_iso(self):
        s = "2025-08-26T15:03:29.583+0800"
        t = parse_jvm_timestamp(s)
        iso = format_timestamp_iso(t, milliseconds=True, include_tz=False)
        assert iso is not None
        # Should look like ISO without timezone suffix
        assert 'T' in iso and '+' not in iso and '-' in iso[:10]

    def test_dst_boundary_consistency(self):
        # US DST spring forward in 2021: at 02:00 -0500 -> 03:00 -0400
        before = "2021-03-14T01:59:59-0500"
        after = "2021-03-14T03:00:00-0400"
        tb = parse_jvm_timestamp(before)
        ta = parse_jvm_timestamp(after)
        assert tb is not None and ta is not None
        assert abs(ta - tb - 1.0) < 1e-6, f"Expected 1-second difference across DST boundary, got {ta - tb}"

    def test_ensure_monotonic(self):
        series = ["2025-08-26T15:00:00+0000", "2025-08-26T14:59:59+0000", "2025-08-26T15:00:01+0000"]
        out = ensure_monotonic(series)
        assert out[0] <= out[1] <= out[2], "Result should be non-decreasing"
