#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IBM J9VM GC日志解析器
支持解析IBM J9 JVM生成的GC日志 (适用于真实生产环境格式)
提供GC事件、内存使用统计信息
Author: GC Analysis Team
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from utils.time_utils import normalize_timestamp, parse_timestamp


@dataclass
class J9GCEvent:
    """IBM J9 GC事件数据结构 - 适应真实生产环境格式"""

    timestamp: Optional[str]
    gc_type: str  # 'scavenge', 'global', 'concurrent'
    duration: float  # GC持续时间（毫秒）
    heap_before: int  # GC前堆大小（字节）
    heap_after: int  # GC后堆大小（字节）
    heap_total: int  # 总堆大小（字节）

    # 扩展字段以适应真实日志格式
    context_id: Optional[str] = None
    trigger_reason: Optional[str] = None
    nursery_before: Optional[int] = None  # Nursery区域GC前大小
    nursery_after: Optional[int] = None  # Nursery区域GC后大小
    nursery_total: Optional[int] = None  # Nursery区域总大小
    tenure_before: Optional[int] = None  # Tenure区域GC前大小
    tenure_after: Optional[int] = None  # Tenure区域GC后大小
    tenure_total: Optional[int] = None  # Tenure区域总大小
    allocate_before: Optional[int] = None  # Allocate区域GC前大小
    allocate_after: Optional[int] = None  # Allocate区域GC后大小
    survivor_before: Optional[int] = None  # Survivor区域GC前大小
    survivor_after: Optional[int] = None  # Survivor区域GC后大小
    gc_id: Optional[str] = None
    interval_ms: Optional[float] = None

    # Metaspace信息
    metaspace_before: Optional[int] = None  # GC前Metaspace使用量（KB）
    metaspace_after: Optional[int] = None  # GC后Metaspace使用量（KB）
    metaspace_total: Optional[int] = None  # Metaspace总大小（KB）
    metaspace_committed: Optional[int] = None  # Metaspace已提交大小（KB）


class J9LogParser:
    """IBM J9 GC日志解析器 - 适用于真实生产环境格式"""

    def __init__(self) -> None:
        self._tag_pattern = re.compile(r"<[^>]+>")
        self._attribute_pattern = re.compile(r"([\w:-]+)=\"([^\"]*)\"")

    def parse_gc_log(self, log_content: str) -> Dict:
        """解析IBM J9 GC日志内容"""
        events = self._extract_gc_events(log_content or "")
        return self._analyze_events(events)

    # ------------------------------------------------------------------
    # Parsing helpers
    # ------------------------------------------------------------------
    def _extract_gc_events(self, log_content: str) -> List[J9GCEvent]:
        events: List[J9GCEvent] = []
        completed_metas: List[Dict] = []
        in_progress: Dict[str, Dict] = {}
        active_key: Optional[str] = None
        id_occurrences: Dict[str, int] = {}

        content = (log_content or "").replace("\r", "")
        for raw_tag in self._tag_pattern.findall(content):
            if raw_tag.startswith("<?") or raw_tag.startswith("<!"):
                # 跳过XML声明和注释/CDATA
                continue

            tag_name = self._tag_name(raw_tag)
            if not tag_name or tag_name.startswith("!"):
                continue

            is_closing = raw_tag.startswith("</")

            if tag_name == "gc-start":
                if is_closing:
                    if active_key and active_key in in_progress:
                        in_progress[active_key]["in_start"] = False
                    continue

                attrs = self._parse_attributes(raw_tag)
                raw_id = attrs.get("id")
                unique_id = self._assign_unique_id(raw_id, id_occurrences)
                start_timestamp = attrs.get("timestamp")
                normalized_start = normalize_timestamp(start_timestamp)

                event = J9GCEvent(
                    timestamp=normalized_start
                    or (start_timestamp.strip() if isinstance(start_timestamp, str) else None),
                    gc_type=attrs.get("type", "unknown"),
                    duration=0.0,
                    heap_before=0,
                    heap_after=0,
                    heap_total=0,
                    context_id=attrs.get("contextid"),
                    gc_id=unique_id,
                )

                meta = {
                    "event": event,
                    "start_ts": start_timestamp,
                    "start_dt": parse_timestamp(start_timestamp),
                    "end_dt": None,
                    "end_ts_norm": None,
                    "in_start": True,
                    "in_end": False,
                    "unique_id": unique_id,
                    "raw_id": raw_id,
                }

                key = raw_id or unique_id
                in_progress[key] = meta
                active_key = key
                continue

            if tag_name == "gc-end":
                if not is_closing:
                    attrs = self._parse_attributes(raw_tag)
                    raw_id = attrs.get("id")
                    key_candidates = []
                    if raw_id:
                        key_candidates.append(raw_id)
                    if active_key and active_key not in key_candidates:
                        key_candidates.append(active_key)

                    meta = None
                    key = None
                    for candidate in key_candidates:
                        if candidate in in_progress:
                            meta = in_progress[candidate]
                            key = candidate
                            break

                    if meta is None:
                        unique_id = self._assign_unique_id(raw_id, id_occurrences)
                        timestamp = attrs.get("timestamp")
                        normalized_ts = normalize_timestamp(timestamp)
                        event = J9GCEvent(
                            timestamp=normalized_ts
                            or (timestamp.strip() if isinstance(timestamp, str) else None),
                            gc_type=attrs.get("type", "unknown"),
                            duration=0.0,
                            heap_before=0,
                            heap_after=0,
                            heap_total=0,
                            context_id=attrs.get("contextid"),
                            gc_id=unique_id,
                        )
                        meta = {
                            "event": event,
                            "start_ts": timestamp,
                            "start_dt": parse_timestamp(timestamp),
                            "end_dt": parse_timestamp(timestamp),
                            "end_ts_norm": normalized_ts,
                            "in_start": False,
                            "in_end": True,
                            "unique_id": unique_id,
                            "raw_id": raw_id,
                        }
                        key = raw_id or unique_id
                        in_progress[key] = meta
                    else:
                        timestamp = attrs.get("timestamp")
                        normalized_ts = normalize_timestamp(timestamp)
                        if attrs.get("type"):
                            meta["event"].gc_type = attrs["type"]
                        if attrs.get("contextid") and not meta["event"].context_id:
                            meta["event"].context_id = attrs["contextid"]
                        meta["end_dt"] = parse_timestamp(timestamp)
                        if normalized_ts:
                            meta["end_ts_norm"] = normalized_ts

                    duration = self._safe_float(attrs.get("durationms"))
                    if duration is not None:
                        meta["event"].duration = duration

                    meta["in_start"] = False
                    meta["in_end"] = True
                    active_key = key
                    continue

                # gc-end closing tag
                if active_key and active_key in in_progress:
                    meta = in_progress.pop(active_key)
                    event = meta["event"]
                    if not event.timestamp:
                        if meta.get("end_ts_norm"):
                            event.timestamp = meta["end_ts_norm"]
                        elif meta.get("start_dt"):
                            event.timestamp = normalize_timestamp(
                                meta["start_dt"].isoformat()
                            )
                    completed_metas.append(meta)
                active_key = None
                continue

            if tag_name == "mem-info" and not is_closing:
                if active_key and active_key in in_progress:
                    attrs = self._parse_attributes(raw_tag)
                    used, total = self._extract_used_total(attrs)
                    meta = in_progress[active_key]
                    event = meta["event"]
                    if meta["in_start"]:
                        if used is not None:
                            event.heap_before = used
                        if total is not None:
                            event.heap_total = total
                    elif meta["in_end"]:
                        if used is not None:
                            event.heap_after = used
                        if total is not None:
                            event.heap_total = total
                continue

            if tag_name == "mem" and not is_closing:
                if active_key and active_key in in_progress:
                    attrs = self._parse_attributes(raw_tag)
                    mem_type = attrs.get("type")
                    if not mem_type:
                        continue
                    used, total = self._extract_used_total(attrs)
                    meta = in_progress[active_key]
                    event = meta["event"]

                    if mem_type == "nursery":
                        if total is not None:
                            event.nursery_total = total
                        if meta["in_start"] and used is not None:
                            event.nursery_before = used
                        elif meta["in_end"] and used is not None:
                            event.nursery_after = used
                    elif mem_type == "tenure":
                        if total is not None:
                            event.tenure_total = total
                        if meta["in_start"] and used is not None:
                            event.tenure_before = used
                        elif meta["in_end"] and used is not None:
                            event.tenure_after = used
                    elif mem_type == "allocate":
                        if meta["in_start"] and used is not None:
                            event.allocate_before = used
                        elif meta["in_end"] and used is not None:
                            event.allocate_after = used
                    elif mem_type == "survivor":
                        if meta["in_start"] and used is not None:
                            event.survivor_before = used
                        elif meta["in_end"] and used is not None:
                            event.survivor_after = used
                continue

            if tag_name == "allocation-stats" and not is_closing:
                if active_key and active_key in in_progress:
                    attrs = self._parse_attributes(raw_tag)
                    total_bytes = attrs.get("totalBytes")
                    if total_bytes and not in_progress[active_key]["event"].trigger_reason:
                        in_progress[active_key]["event"].trigger_reason = (
                            f"allocation request: {total_bytes} bytes"
                        )
                continue

            if tag_name == "trigger" and not is_closing:
                if active_key and active_key in in_progress:
                    attrs = self._parse_attributes(raw_tag)
                    reason = attrs.get("reason") or attrs.get("detail")
                    if reason and not in_progress[active_key]["event"].trigger_reason:
                        in_progress[active_key]["event"].trigger_reason = reason
                continue

        # 处理未闭合的事件（例如部分XML块）
        for key, meta in list(in_progress.items()):
            event = meta["event"]
            if not event.timestamp:
                if meta.get("end_ts_norm"):
                    event.timestamp = meta["end_ts_norm"]
                elif meta.get("start_dt"):
                    event.timestamp = normalize_timestamp(meta["start_dt"].isoformat())
                else:
                    event.timestamp = None
            completed_metas.append(meta)
            in_progress.pop(key)

        completed_metas.sort(key=self._meta_sort_key)

        previous_datetime = None
        for meta in completed_metas:
            event = meta["event"]
            start_dt = meta.get("start_dt") or (
                parse_timestamp(event.timestamp) if event.timestamp else None
            )
            if start_dt is None and meta.get("end_dt"):
                start_dt = meta["end_dt"]

            normalized_ts = normalize_timestamp(event.timestamp) if event.timestamp else None
            if normalized_ts:
                event.timestamp = normalized_ts

            if start_dt and previous_datetime:
                if (start_dt.tzinfo is None) != (previous_datetime.tzinfo is None):
                    event.interval_ms = None
                else:
                    diff_ms = (start_dt - previous_datetime).total_seconds() * 1000.0
                    event.interval_ms = round(diff_ms, 3) if diff_ms >= 0 else 0.0
            else:
                event.interval_ms = None

            if start_dt:
                previous_datetime = start_dt

            events.append(event)

        return events

    def _parse_attributes(self, raw_tag: str) -> Dict[str, str]:
        return {key: value for key, value in self._attribute_pattern.findall(raw_tag)}

    def _tag_name(self, raw_tag: str) -> Optional[str]:
        match = re.match(r"</?\s*([^\s>/]+)", raw_tag)
        if not match:
            return None
        return match.group(1)

    def _assign_unique_id(self, raw_id: Optional[str], occurrences: Dict[str, int]) -> str:
        if not raw_id:
            synthetic_key = "synthetic"
            count = occurrences.get(synthetic_key, 0)
            occurrences[synthetic_key] = count + 1
            return f"{synthetic_key}#{count}" if count else synthetic_key

        count = occurrences.get(raw_id, 0)
        occurrences[raw_id] = count + 1
        if count == 0:
            return raw_id
        return f"{raw_id}#{count}"

    def _meta_sort_key(self, meta: Dict) -> str:
        candidates = [
            meta.get("start_ts"),
            meta.get("end_ts_norm"),
            meta["event"].timestamp,
        ]
        for candidate in candidates:
            normalized = normalize_timestamp(candidate) if candidate else None
            if normalized:
                return normalized
        return ""

    def _extract_used_total(self, attrs: Dict[str, str]) -> Tuple[Optional[int], Optional[int]]:
        total = self._safe_int(attrs.get("total"))
        free = self._safe_int(attrs.get("free"))
        if total is None or free is None:
            return None, total

        used = total - free
        if used < 0:
            used = 0
        return used, total

    @staticmethod
    def _safe_int(value: Optional[str]) -> Optional[int]:
        if value is None:
            return None
        stripped = value.strip().lower()
        if stripped in {"nan", "inf", "+inf", "infinity", "+infinity", "-inf", "-infinity"}:
            return None
        cleaned = stripped.replace("_", "")
        try:
            if "." in cleaned or "e" in cleaned:
                return int(float(cleaned))
            return int(cleaned)
        except ValueError:
            return None

    @staticmethod
    def _safe_float(value: Optional[str]) -> Optional[float]:
        if value is None:
            return None
        stripped = value.strip().lower()
        if stripped in {"nan", "inf", "+inf", "infinity", "+infinity", "-inf", "-infinity"}:
            return None
        cleaned = stripped.replace("_", "")
        try:
            return float(cleaned)
        except ValueError:
            return None

    # ------------------------------------------------------------------
    # Aggregation helpers
    # ------------------------------------------------------------------
    def _analyze_events(self, events: List[J9GCEvent]) -> Dict:
        if not events:
            return {
                "gc_count": {"scavenge": 0, "global": 0, "concurrent": 0, "total": 0},
                "total_time": 0.0,
                "avg_time": 0.0,
                "max_time": 0.0,
                "min_time": 0.0,
                "memory_stats": {
                    "avg_heap_before": 0,
                    "avg_heap_after": 0,
                    "max_heap_used": 0,
                    "total_reclaimed": 0,
                    "avg_nursery_before": 0,
                    "avg_nursery_after": 0,
                },
                "events": [],
            }

        gc_count = {"scavenge": 0, "global": 0, "concurrent": 0}
        for event in events:
            gc_type = event.gc_type or "unknown"
            if gc_type in gc_count:
                gc_count[gc_type] += 1
            else:
                gc_count.setdefault("other", 0)
                gc_count["other"] += 1
        gc_count["total"] = len(events)

        durations = [event.duration for event in events if event.duration is not None]
        total_time = sum(durations)
        avg_time = total_time / len(durations) if durations else 0.0
        max_time = max(durations) if durations else 0.0
        min_time = min(durations) if durations else 0.0

        heap_before_sizes = [event.heap_before for event in events if event.heap_before]
        heap_after_sizes = [event.heap_after for event in events if event.heap_after]
        reclaimed_amounts = [
            event.heap_before - event.heap_after
            for event in events
            if event.heap_before and event.heap_after
        ]

        nursery_before_sizes = [
            event.nursery_before for event in events if event.nursery_before is not None
        ]
        nursery_after_sizes = [
            event.nursery_after for event in events if event.nursery_after is not None
        ]

        memory_stats = {
            "avg_heap_before": sum(heap_before_sizes) / len(heap_before_sizes)
            if heap_before_sizes
            else 0,
            "avg_heap_after": sum(heap_after_sizes) / len(heap_after_sizes)
            if heap_after_sizes
            else 0,
            "max_heap_used": max(heap_before_sizes) if heap_before_sizes else 0,
            "total_reclaimed": sum(reclaimed_amounts) if reclaimed_amounts else 0,
            "avg_nursery_before": sum(nursery_before_sizes) / len(nursery_before_sizes)
            if nursery_before_sizes
            else 0,
            "avg_nursery_after": sum(nursery_after_sizes) / len(nursery_after_sizes)
            if nursery_after_sizes
            else 0,
        }

        serializable_events = []
        for event in events:
            serializable_events.append(
                {
                    "timestamp": event.timestamp,
                    "gc_type": event.gc_type,
                    "duration": event.duration,
                    "heap_before": event.heap_before,
                    "heap_after": event.heap_after,
                    "heap_total": event.heap_total,
                    "gc_id": event.gc_id,
                    "context_id": event.context_id,
                    "trigger_reason": event.trigger_reason,
                    "nursery_before": event.nursery_before,
                    "nursery_after": event.nursery_after,
                    "nursery_total": event.nursery_total,
                    "tenure_before": event.tenure_before,
                    "tenure_after": event.tenure_after,
                    "tenure_total": event.tenure_total,
                    "allocate_before": event.allocate_before,
                    "allocate_after": event.allocate_after,
                    "survivor_before": event.survivor_before,
                    "survivor_after": event.survivor_after,
                    "interval_ms": event.interval_ms,
                    "metaspace_before": event.metaspace_before,
                    "metaspace_after": event.metaspace_after,
                    "metaspace_total": event.metaspace_total,
                    "metaspace_committed": event.metaspace_committed,
                }
            )

        return {
            "gc_count": gc_count,
            "total_time": total_time,
            "avg_time": avg_time,
            "max_time": max_time,
            "min_time": min_time,
            "memory_stats": memory_stats,
            "events": serializable_events,
        }


# 提供便捷的函数接口

def parse_gc_log(log_content: str) -> Dict:
    """解析IBM J9 GC日志的便捷函数"""
    parser = J9LogParser()
    return parser.parse_gc_log(log_content)


if __name__ == "__main__":
    sample_log = """
<?xml version="1.0" ?>
<verbosegc xmlns="http://www.ibm.com/j9/verbosegc" version="fa000e8_CMPRSS">
<gc-start id="5" type="scavenge" contextid="4" timestamp="2025-08-12T10:30:41.848-05:00">
  <mem-info id="6" free="38984672" total="52428800" percent="74">
    <mem type="nursery" free="0" total="13107200" percent="0">
      <mem type="allocate" free="0" total="6553600" percent="0" />
      <mem type="survivor" free="0" total="6553600" percent="0" />
    </mem>
    <mem type="tenure" free="38984672" total="39321600" percent="99">
      <mem type="soa" free="37018592" total="37355520" percent="99" />
      <mem type="loa" free="1966080" total="1966080" percent="100" />
    </mem>
  </mem-info>
</gc-start>
<allocation-stats totalBytes="6886848" >
  <allocated-bytes non-tlh="984560" tlh="5902288" />
</allocation-stats>
<gc-end id="5" type="scavenge" contextid="4" durationms="4.063" usertimems="11.075" systemtimems="5.067" stalltimems="31.653" timestamp="2025-08-12T10:30:41.852-05:00" activeThreads="16">
  <mem-info id="9" free="43341360" total="52428800" percent="82">
    <mem type="nursery" free="4356688" total="13107200" percent="33">
      <mem type="allocate" free="4356688" total="6553600" percent="66" />
      <mem type="survivor" free="0" total="6553600" percent="0" />
    </mem>
  </mem-info>
</gc-end>
</verbosegc>
"""
    result = parse_gc_log(sample_log)
    from pprint import pprint

    pprint(result)
