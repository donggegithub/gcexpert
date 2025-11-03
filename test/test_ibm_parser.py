#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression-oriented smoke tests for the IBM J9 parser."""

import os
import sys

import pytest

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from parser.ibm_parser import J9LogParser, parse_gc_log
from utils.log_loader import LogLoader, GCLogType


class TestJ9LogParserBasics:
    """Basic sanity checks against the legacy sample fixture."""

    def setup_method(self) -> None:
        self.parser = J9LogParser()
        self.test_data_dir = os.path.join(os.path.dirname(__file__), "data")
        self.sample_j9_log_path = os.path.join(self.test_data_dir, "sample_j9.log")

        loader = LogLoader()
        self.log_content, self.log_type = loader.load_log_file(self.sample_j9_log_path)
        self.result = self.parser.parse_gc_log(self.log_content)

    def test_log_type_detection(self) -> None:
        assert self.log_type == GCLogType.IBM_J9

    def test_event_counts(self) -> None:
        counts = self.result["gc_count"]
        assert counts == {"scavenge": 1, "global": 1, "concurrent": 0, "total": 2}

    def test_event_payloads(self) -> None:
        events = self.result["events"]
        assert len(events) == 2

        first = events[0]
        assert first["gc_type"] == "scavenge"
        assert first["timestamp"] == "2025-08-12T10:30:41.848000"
        assert first["duration"] == pytest.approx(4.063)
        assert first["heap_before"] == 13444128
        assert first["heap_after"] == 9087440
        assert first["trigger_reason"] == "allocation request: 6886848 bytes"

        second = events[1]
        assert second["gc_type"] == "global"
        assert second["timestamp"] == "2025-08-12T10:31:45.123000"
        assert second["duration"] == pytest.approx(120.456)
        assert second["interval_ms"] == pytest.approx(63275.0)
        assert second["trigger_reason"] is None

    def test_convenience_function(self) -> None:
        result = parse_gc_log(self.log_content)
        assert result["gc_count"] == self.result["gc_count"]
        assert result["total_time"] == pytest.approx(124.519)

    def test_empty_log(self) -> None:
        empty = self.parser.parse_gc_log("")
        assert empty["gc_count"]["total"] == 0
        assert empty["events"] == []


def test_malformed_input_is_tolerated() -> None:
    parser = J9LogParser()
    malformed = """
    <verbosegc>
      <gc-end id="1" type="scavenge" durationms="1.0" timestamp="2025-01-01T00:00:00Z"></gc-end>
      <gc-start id="2" type="global" timestamp="2025-01-01T00:10:00Z">
    """
    result = parser.parse_gc_log(malformed)
    assert result["gc_count"]["total"] >= 1
    for event in result["events"]:
        assert event["timestamp"] is not None
