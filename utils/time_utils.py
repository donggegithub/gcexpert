#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Time utility helpers for GC log parsing."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

_OFFSET_PATTERN = re.compile(r"([+-])(\d{2}):?(\d{2})$")


def _sanitize_offset(timestamp: str) -> str:
    """Ensure numeric timezone offsets include a colon (e.g. +0530 -> +05:30)."""
    match = _OFFSET_PATTERN.search(timestamp)
    if not match:
        return timestamp
    sign, hours, minutes = match.groups()
    return f"{timestamp[:match.start()]}{sign}{hours}:{minutes}"


def parse_timestamp(timestamp: Optional[str]) -> Optional[datetime]:
    """Parse an ISO8601-like timestamp into a datetime, handling loose offsets."""
    if timestamp is None:
        return None
    ts = timestamp.strip()
    if not ts:
        return None

    if ts.endswith("Z"):
        ts = f"{ts[:-1]}+00:00"

    ts = _sanitize_offset(ts)

    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        # Fallbacks: drop fractional seconds or timezone if present
        base = ts
        if "+" in ts or "-" in ts[10:]:
            # Remove timezone and retry
            base = ts[: ts.rfind("+")] if "+" in ts[10:] else ts[: ts.rfind("-")]
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(base, fmt)
            except ValueError:
                continue
    return None


def normalize_timestamp(timestamp: Optional[str]) -> Optional[str]:
    """Normalize timestamps to ISO8601. When timezone exists, convert to UTC 'Z'."""
    dt = parse_timestamp(timestamp)
    if dt is None:
        if isinstance(timestamp, str):
            stripped = timestamp.strip()
            return stripped if stripped else None
        return None

    if dt.tzinfo is None:
        return dt.isoformat()

    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def diff_milliseconds(earlier: Optional[str], later: Optional[str]) -> Optional[float]:
    """Return the millisecond delta between two timestamps (later - earlier)."""
    earlier_dt = parse_timestamp(earlier)
    later_dt = parse_timestamp(later)
    if earlier_dt is None or later_dt is None:
        return None

    if (earlier_dt.tzinfo is None) != (later_dt.tzinfo is None):
        return None

    diff = later_dt - earlier_dt
    return diff.total_seconds() * 1000.0
