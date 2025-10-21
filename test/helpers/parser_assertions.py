#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Shared assertions for parser golden fixtures.
Compares parser output against ground-truth snapshots with readable diffs
and numeric tolerance for aggregated metrics.
"""

import json
from typing import Any, Dict


def _tolerance(expected: float, pct: float, ms: float) -> float:
    return max(abs(expected) * pct, ms)


def _num_close(a: float, b: float, pct: float, ms: float) -> bool:
    tol = _tolerance(b, pct, ms)
    return abs(a - b) <= tol


def _pretty_diff_dict(expected: Dict[str, Any], actual: Dict[str, Any]) -> str:
    exp = json.dumps(expected, indent=2, sort_keys=True, ensure_ascii=False)
    act = json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False)
    # Provide a unified string that helps pytest show diff
    return f"\nExpected:\n{exp}\n\nActual:\n{act}\n"


def assert_parser_result_close(actual: Dict[str, Any], expected: Dict[str, Any], pct: float = 0.005, ms: float = 1.0) -> None:
    """
    - Event counts must match exactly (young/mixed/full/concurrent and total if present)
    - Pause aggregates (total/avg/max/min) must be within max(pct, ms)
    """
    # GC counts
    if 'gc_count' in expected:
        for k, v in expected['gc_count'].items():
            assert actual['gc_count'].get(k) == v, _pretty_diff_dict(expected['gc_count'], actual['gc_count'])

    # Aggregated pauses
    for key in ['total_pause', 'avg_pause', 'max_pause', 'min_pause']:
        if key in expected:
            assert _num_close(actual.get(key, 0.0), expected[key], pct, ms), (
                f"Mismatch for {key}: actual={actual.get(key)} expected={expected[key]} "
                f"(tol<=max({pct*100:.2f}%, {ms}ms))\n" + _pretty_diff_dict({key: expected[key]}, {key: actual.get(key)})
            )

    # Optional: expected event length
    if 'events_len' in expected:
        assert len(actual.get('events', [])) == expected['events_len'], _pretty_diff_dict({'events_len': expected['events_len']}, {'events_len': len(actual.get('events', []))})


def assert_event_schema_invariants(actual: Dict[str, Any]) -> None:
    """Basic schema invariants across all events.
    - Non-negative fields for heap/regional counts
    - heap_before/after <= heap_total when heap_total>0
    """
    for ev in actual.get('events', []):
        hb = ev.get('heap_before', 0)
        ha = ev.get('heap_after', 0)
        ht = ev.get('heap_total', 0)
        assert hb >= 0 and ha >= 0 and ht >= 0, f"Negative heap values in event: {ev}"
        if ht > 0:
            assert hb <= ht and ha <= ht, f"Heap exceeds total in event: {ev}"


def parse_ts_to_datetime(ts: str):
    """Helper used by tests to parse timestamps in logs/snapshots.
    Accepts formats like 2025-08-26T15:03:29.583+0800 or +08:00.
    """
    from datetime import datetime, timezone
    # normalize +08:00 to +0800 to satisfy %z
    if not ts:
        return None
    if len(ts) >= 6 and ts[-3] == ':' and ts[-6] in ['+', '-']:
        ts = ts[:-3] + ts[-2:]
    for fmt in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z'):
        try:
            return datetime.strptime(ts, fmt)
        except Exception:
            pass
    # fallback without tz
    for fmt in ('%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S'):
        try:
            dt = datetime.strptime(ts, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return None
