#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import sys
import json
import random

# Ensure test helpers can be imported
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(project_root, 'test'))

from parser.g1_parser import G1LogParser
from helpers.parser_assertions import (
    assert_parser_result_close,
    assert_event_schema_invariants,
    parse_ts_to_datetime,
)


DATA_DIR = os.path.join(os.path.dirname(__file__), 'data', 'g1_golden')


def _read(path: str) -> str:
    with open(path, 'r', encoding='utf-8', errors='ignore') as f:
        return f.read()


def _load_json(path: str):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def test_simple_golden():
    parser = G1LogParser()
    log = _read(os.path.join(DATA_DIR, 'simple.log'))
    expected = _load_json(os.path.join(DATA_DIR, 'simple_expected.json'))
    result = parser.parse_gc_log(log)

    assert_parser_result_close(result, expected)
    assert_event_schema_invariants(result)


def test_adversarial_golden():
    parser = G1LogParser()
    log = _read(os.path.join(DATA_DIR, 'adversarial.log'))
    expected = _load_json(os.path.join(DATA_DIR, 'adversarial_expected.json'))
    result = parser.parse_gc_log(log)

    assert_parser_result_close(result, expected)
    assert_event_schema_invariants(result)

    # Error reporting: should contain at least missing end and heap validation
    errors = result.get('errors', [])
    assert any('event_incomplete' in e for e in errors), f"Expected missing-end error, got: {errors}"
    assert any('heap_exceeds_total' in e for e in errors), f"Expected heap validation error, got: {errors}"


def test_group_ordering_robustness_shuffle_groups():
    """Shuffling event groups (by GC id) should not change aggregates beyond tolerance."""
    parser = G1LogParser()
    src = _read(os.path.join(DATA_DIR, 'simple.log'))
    groups = {}
    for line in src.splitlines():
        if 'GC(' in line:
            # extract gc id
            try:
                gc_id = int(line.split('GC(')[1].split(')')[0])
            except Exception:
                gc_id = -1
            groups.setdefault(gc_id, []).append(line)
        else:
            groups.setdefault(-1, []).append(line)
    ordered_groups = [v for k, v in sorted(groups.items(), key=lambda kv: kv[0]) if k != -1]
    rnd = random.Random(0)
    rnd.shuffle(ordered_groups)
    shuffled_lines = []
    for g in ordered_groups:
        shuffled_lines.extend(g)
    shuffled = "\n".join(shuffled_lines) + "\n"

    base = parser.parse_gc_log(src)
    shuf = parser.parse_gc_log(shuffled)
    expected = {
        'gc_count': base['gc_count'],
        'total_pause': base['total_pause'],
        'avg_pause': base['avg_pause'],
        'max_pause': base['max_pause'],
        'min_pause': base['min_pause'],
        'events_len': len(base['events'])
    }
    assert_parser_result_close(shuf, expected)


def test_timestamps_monotonic_and_tz_aware():
    parser = G1LogParser()
    log = _read(os.path.join(DATA_DIR, 'adversarial.log'))
    result = parser.parse_gc_log(log)
    dts = [parse_ts_to_datetime(ev.get('timestamp')) for ev in result.get('events', [])]
    # all timestamps parseable and non-decreasing
    assert all(dt is not None for dt in dts), f"Unparseable timestamps: {dts}"
    prev = None
    for dt in dts:
        if prev is not None:
            assert dt >= prev, f"Timestamps not monotonic: {dts}"
        prev = dt
