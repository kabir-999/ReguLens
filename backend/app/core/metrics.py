"""Minimal in-process metrics registry with Prometheus text exposition."""

from __future__ import annotations

import threading
from collections import defaultdict

_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120)


def _labels(labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((labels or {}).items()))


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.counters: dict[str, dict[tuple, float]] = defaultdict(lambda: defaultdict(float))
        self.hist: dict[str, dict[tuple, list[float]]] = defaultdict(dict)

    def inc(self, name: str, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        with self._lock:
            self.counters[name][_labels(labels)] += value

    def observe(self, name: str, seconds: float, labels: dict[str, str] | None = None) -> None:
        key = _labels(labels)
        with self._lock:
            h = self.hist[name].setdefault(key, [0.0] * (len(_BUCKETS) + 2))
            for i, b in enumerate(_BUCKETS):
                if seconds <= b:
                    h[i] += 1
            h[-2] += 1  # count
            h[-1] += seconds  # sum

    def observe_request(self, route: str, method: str, seconds: float) -> None:
        self.observe("http_request_duration_seconds", seconds, {"route": route, "method": method})

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            for name, series in self.counters.items():
                lines.append(f"# TYPE regulens_{name} counter")
                for key, val in series.items():
                    lines.append(f"regulens_{name}{_fmt(key)} {val}")
            for name, series in self.hist.items():
                lines.append(f"# TYPE regulens_{name} histogram")
                for key, h in series.items():
                    for i, b in enumerate(_BUCKETS):
                        lines.append(f"regulens_{name}_bucket{_fmt(key + (('le', str(b)),))} {h[i]}")
                    lines.append(f"regulens_{name}_bucket{_fmt(key + (('le', '+Inf'),))} {h[-2]}")
                    lines.append(f"regulens_{name}_count{_fmt(key)} {h[-2]}")
                    lines.append(f"regulens_{name}_sum{_fmt(key)} {h[-1]:.6f}")
        return "\n".join(lines) + "\n"

    def snapshot(self) -> dict:
        with self._lock:
            out: dict = {"counters": {}, "latency": {}}
            for name, series in self.counters.items():
                out["counters"][name] = {",".join(f"{k}={v}" for k, v in key) or "total": val
                                         for key, val in series.items()}
            for name, series in self.hist.items():
                agg_count = sum(h[-2] for h in series.values())
                agg_sum = sum(h[-1] for h in series.values())
                out["latency"][name] = {"count": agg_count, "avg_ms": round(1000 * agg_sum / agg_count, 1)
                                        if agg_count else None}
            return out


def _fmt(key: tuple) -> str:
    if not key:
        return ""
    inner = ",".join(f'{k}="{str(v).replace(chr(34), "")}"' for k, v in key)
    return "{" + inner + "}"


metrics = Metrics()
