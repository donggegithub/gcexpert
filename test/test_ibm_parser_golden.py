#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Golden regression suite for the IBM J9 parser."""

import os
import sys
from typing import List

import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from parser.ibm_parser import J9LogParser
from test.utils.golden_assertions import (
    assert_parser_output_matches_golden,
    iter_fixture_names,
    load_fixture,
)
from utils.time_utils import diff_milliseconds


@pytest.mark.parametrize("fixture_name", iter_fixture_names(), ids=lambda name: name)
def test_j9_golden_regressions(fixture_name: str) -> None:
    fixture = load_fixture(fixture_name)
    parser = J9LogParser()
    actual = parser.parse_gc_log(fixture["xml"])
    assert_parser_output_matches_golden(actual, fixture["expected"])


@pytest.mark.parametrize("fixture_name", iter_fixture_names(), ids=lambda name: f"order::{name}")
def test_event_ordering_and_intervals(fixture_name: str) -> None:
    fixture = load_fixture(fixture_name)
    parser = J9LogParser()
    actual = parser.parse_gc_log(fixture["xml"])

    timestamps: List[str] = [
        ts for ts in (event.get("timestamp") for event in actual["events"]) if ts
    ]
    assert timestamps == sorted(timestamps)

    previous_timestamp: str | None = None
    for event in actual["events"]:
        interval = event.get("interval_ms")
        if interval is not None:
            assert interval >= 0.0
        if previous_timestamp and event.get("timestamp") and interval is not None:
            diff = diff_milliseconds(previous_timestamp, event["timestamp"])
            if diff is not None:
                assert abs(interval - diff) <= 1.0
        previous_timestamp = event.get("timestamp")


def test_diff_failure_reports_context() -> None:
    actual = {"events": [{"duration": 1.0, "gc_id": "x"}]}
    expected = {"events": [{"duration": 2.0, "gc_id": "x"}]}

    with pytest.raises(AssertionError) as excinfo:
        assert_parser_output_matches_golden(actual, expected)

    message = str(excinfo.value)
    assert "events[0].duration" in message
    assert "Δ=" in message
