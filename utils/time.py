#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Canonical time utilities for GC log analysis.

Features:
- Robust parsing of JVM log timestamps (ISO-8601 with/without numeric TZ offset, relative "Xs", numeric seconds)
- Timezone normalization to UTC epoch seconds
- Deterministic timestamp rounding semantics across modules
- Formatting helpers for consistent ISO strings
"""

from __future__ import annotations

import re
import math
from datetime import datetime, timezone, timedelta
from typing import Optional, Union, List

TimestampLike = Union[str, float, int, datetime]


_ISO_WITH_TZ_COMPACT = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)([+-]\d{2})(\d{2})$")
_ISO_WITH_TZ_COLON = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)([+-]\d{2}):(\d{2})$")
_RELATIVE_SECONDS = re.compile(r"^(?P<sec>\d+(?:\.\d+)?)s$")


def _coerce_datetime(dt: datetime) -> datetime:
    """Ensure datetime is timezone-aware in UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_jvm_timestamp(value: TimestampLike, *, assume_utc_for_naive: bool = True) -> Optional[float]:
    """Parse various JVM timestamp representations into UTC epoch seconds (float).

    Supported inputs:
    - ISO8601 with numeric offset: 2025-08-26T15:03:29.583+0800 or +08:00
    - ISO8601 without offset (naive): 2025-08-12T10:30:41.852 (assumed UTC by default)
    - Relative seconds: "1434.841s"
    - Numeric seconds (int/float)
    - datetime objects

    Returns UTC epoch seconds as float, or None if parsing fails.
    """
    if value is None:
        return None

    # Datetime object path
    if isinstance(value, datetime):
        return _coerce_datetime(value).timestamp()

    # Numeric path
    if isinstance(value, (int, float)):
        # Already epoch seconds or relative seconds; treat as seconds
        return float(value)

    # String path
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None

        # Relative seconds like "123.45s"
        m = _RELATIVE_SECONDS.match(s)
        if m:
            try:
                return float(m.group('sec'))
            except Exception:
                return None

        # ISO with compact timezone "+0800" or "-0230"
        m = _ISO_WITH_TZ_COMPACT.match(s)
        if m:
            base, hh, mm = m.groups()
            try:
                dt = datetime.fromisoformat(base)
                sign = -1 if hh.startswith('-') else 1
                hours = abs(int(hh))
                minutes = int(mm)
                offset = sign * (hours * 60 + minutes)
                tz = timezone(timedelta(minutes=offset))
                return dt.replace(tzinfo=tz).astimezone(timezone.utc).timestamp()
            except Exception:
                return None

        # ISO with colon timezone "+08:00"
        m = _ISO_WITH_TZ_COLON.match(s)
        if m:
            base, hh, mm = m.groups()
            try:
                dt = datetime.fromisoformat(base)
                sign = -1 if hh.startswith('-') else 1
                hours = abs(int(hh))
                minutes = int(mm)
                offset = sign * (hours * 60 + minutes)
                tz = timezone(timedelta(minutes=offset))
                return dt.replace(tzinfo=tz).astimezone(timezone.utc).timestamp()
            except Exception:
                return None

        # Pure ISO8601 (naive)
        # Also handle cases like "2025-08-26T15:03:29.583+0800" already covered above.
        try:
            if 'T' in s:
                # Remove trailing offset artifact like "+0000" that didn't match regex (unlikely)
                # or remove trailing timezone abbreviation if present (rare in these logs)
                # But primarily, if there's a trailing + or - part, the above should have matched.
                dt = datetime.fromisoformat(s)
                if dt.tzinfo is not None:
                    return dt.astimezone(timezone.utc).timestamp()
                else:
                    # Naive
                    if assume_utc_for_naive:
                        return dt.replace(tzinfo=timezone.utc).timestamp()
                    else:
                        # If not assuming UTC, cannot parse reliably
                        return None
            # Fallback: try raw float string
            return float(s)
        except Exception:
            # Last resort: extract leading numeric seconds
            try:
                return float(re.findall(r"-?\d+(?:\.\d+)?", s)[0])
            except Exception:
                return None

    # Unknown type
    return None


def round_ts(ts: TimestampLike, window: float, mode: str = 'round') -> Optional[float]:
    """Round a timestamp to a multiple of window seconds with deterministic semantics.

    - mode='floor' => toward -inf
    - mode='ceil'  => toward +inf
    - mode='round' => half-up (0.5 rounds away from 0), deterministic across platforms

    Returns None if ts cannot be parsed.
    """
    if window is None:
        raise ValueError("window must be provided")
    if window <= 0:
        raise ValueError("window must be positive")

    t = parse_jvm_timestamp(ts)
    if t is None:
        return None

    x = t / window

    if mode == 'floor':
        k = math.floor(x)
    elif mode == 'ceil':
        k = math.ceil(x)
    elif mode == 'round':
        # Deterministic half-up away from zero
        frac, whole = math.modf(x)
        # math.modf returns (fractional, integer) where integer keeps sign
        if abs(frac) > 0.5:
            k = math.floor(x) + (1 if x > 0 else -1)
        elif abs(frac) < 0.5:
            k = math.floor(x)
        else:
            # exactly .5 in magnitude
            k = math.floor(x) + (1 if x >= 0 else -1)
    else:
        raise ValueError("mode must be one of 'floor', 'ceil', or 'round'")

    return k * window


def format_timestamp_iso(ts: TimestampLike, *, tz: timezone = timezone.utc, milliseconds: bool = True, include_tz: bool = False) -> Optional[str]:
    """Format a timestamp as ISO string.

    - ts can be epoch seconds, datetime, or parseable string
    - tz selects target timezone for display (default UTC)
    - if include_tz is False, timezone suffix is omitted (for UI compatibility)
    - milliseconds controls ms precision
    """
    t = parse_jvm_timestamp(ts)
    if t is None:
        return None

    dt = datetime.fromtimestamp(t, tz=timezone.utc).astimezone(tz)
    if milliseconds:
        base = dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
    else:
        base = dt.strftime("%Y-%m-%dT%H:%M:%S")

    if include_tz:
        # Produce "+HH:MM" style
        offset = dt.utcoffset() or timedelta(0)
        total_minutes = int(offset.total_seconds() // 60)
        sign = '+' if total_minutes >= 0 else '-'
        total_minutes = abs(total_minutes)
        hh = total_minutes // 60
        mm = total_minutes % 60
        return f"{base}{sign}{hh:02d}:{mm:02d}"
    else:
        return base


def ensure_monotonic(timestamps: List[TimestampLike]) -> List[float]:
    """Convert timestamps to monotonic non-decreasing UTC epoch seconds.

    If parsing fails for any element, uses the previous value (or 0 for the first).
    """
    out: List[float] = []
    last = 0.0
    for i, ts in enumerate(timestamps):
        val = parse_jvm_timestamp(ts)
        if val is None:
            # fallback to previous
            out.append(last)
            continue
        if i > 0 and val < last:
            # enforce non-decreasing
            val = last
        out.append(val)
        last = val
    return out
