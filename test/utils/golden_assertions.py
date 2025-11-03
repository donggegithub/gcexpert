#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Helpers for golden fixture based parser regression testing."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Sequence

BASE_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "data" / "j9_golden"

DEFAULT_FIELD_TOLERANCES: Dict[str, float] = {
    "__float__": 1e-3,
    "duration": 1e-2,
    "total_time": 5e-2,
    "avg_time": 5e-2,
    "max_time": 1e-2,
    "min_time": 1e-2,
    "interval_ms": 1.0,
    "heap_before": 1.0,
    "heap_after": 1.0,
    "heap_total": 1.0,
    "nursery_before": 1.0,
    "nursery_after": 1.0,
    "nursery_total": 1.0,
    "tenure_before": 1.0,
    "tenure_after": 1.0,
    "tenure_total": 1.0,
}


def iter_fixture_names() -> List[str]:
    """Return the sorted list of available J9 golden fixture basenames."""
    if not BASE_FIXTURE_DIR.exists():
        return []
    xml_files = {path.stem for path in BASE_FIXTURE_DIR.glob("*.xml")}
    json_files = {path.stem.replace(".expected", "") for path in BASE_FIXTURE_DIR.glob("*.expected.json")}
    return sorted(xml_files & json_files)


def load_fixture(name: str) -> Dict[str, object]:
    """Load the XML and expected JSON for a given fixture base name."""
    xml_path = BASE_FIXTURE_DIR / f"{name}.xml"
    expected_path = BASE_FIXTURE_DIR / f"{name}.expected.json"
    if not xml_path.exists():
        raise FileNotFoundError(f"Missing XML fixture for '{name}': {xml_path}")
    if not expected_path.exists():
        raise FileNotFoundError(f"Missing expected JSON for '{name}': {expected_path}")

    xml_content = xml_path.read_text(encoding="utf-8")
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    return {"name": name, "xml": xml_content, "expected": expected}


def assert_parser_output_matches_golden(
    actual: Mapping[str, object],
    expected: Mapping[str, object],
    *,
    field_tolerances: Mapping[str, float] | None = None,
) -> None:
    """Assert that parser output matches the golden snapshot with tolerances."""

    tolerances: Dict[str, float] = dict(DEFAULT_FIELD_TOLERANCES)
    if field_tolerances:
        tolerances.update(field_tolerances)

    differences: List[str] = []

    if "gc_count" in expected:
        actual_counts = actual.get("gc_count", {})
        for key, exp_value in expected["gc_count"].items():
            act_value = actual_counts.get(key)
            if act_value != exp_value:
                differences.append(
                    f"gc_count.{key}: expected {exp_value}, actual {act_value}"
                )

    if "events" in expected:
        actual_events = list(actual.get("events", []))
        expected_events = list(expected["events"])
        if len(actual_events) != len(expected_events):
            differences.append(
                f"event count mismatch: expected {len(expected_events)}, actual {len(actual_events)}"
            )
        compare_count = min(len(actual_events), len(expected_events))
        for idx in range(compare_count):
            act_event = actual_events[idx]
            exp_event = expected_events[idx]
            for field, exp_value in exp_event.items():
                act_value = act_event.get(field)
                diff = _compare_value(
                    field=field,
                    index=idx,
                    actual_value=act_value,
                    expected_value=exp_value,
                    tolerances=tolerances,
                )
                if diff:
                    differences.append(diff)

    if differences:
        raise AssertionError("\n".join(differences))


def _compare_value(
    *,
    field: str,
    index: int,
    actual_value: object,
    expected_value: object,
    tolerances: Mapping[str, float],
) -> str | None:
    """Return a descriptive diff message if values differ beyond tolerance."""

    location = f"events[{index}].{field}"

    if expected_value is None:
        if actual_value is not None:
            return f"{location}: expected None, actual {actual_value}"
        return None

    if isinstance(expected_value, bool):
        if bool(actual_value) != expected_value:
            return f"{location}: expected {expected_value}, actual {actual_value}"
        return None

    if isinstance(expected_value, (int, float)) and not isinstance(expected_value, bool):
        tolerance = tolerances.get(field, tolerances.get("__float__", 0.0))
        try:
            actual_number = float(actual_value)
        except (TypeError, ValueError):
            return f"{location}: expected numeric {expected_value}, actual {actual_value}"

        if math.isnan(actual_number) or math.isinf(actual_number):
            return f"{location}: expected finite value {expected_value}, actual {actual_value}"

        if math.isclose(actual_number, float(expected_value), abs_tol=tolerance):
            return None

        delta = abs(actual_number - float(expected_value))
        return (
            f"{location}: expected {expected_value}, actual {actual_value} "
            f"(Δ={delta:.6g} > tol={tolerance})"
        )

    # Strings or other comparable types
    if str(actual_value) != str(expected_value):
        return f"{location}: expected '{expected_value}', actual '{actual_value}'"

    return None
