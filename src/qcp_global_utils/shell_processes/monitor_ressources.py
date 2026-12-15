"""Monitor a running subprocess in the background."""

import time
from dataclasses import dataclass
from threading import Thread, Event, Lock
from typing import Optional, Dict, Any

import psutil
from subprocess import Popen

from .process_resources import _BYTES_PER_GIB, _ProcessResourceSampler


@dataclass
class MonitorSnapshot:
    timestamp: float
    rss_GB: float
    cpu_percent: float


def record_snap(
    ps_proc: psutil.Process,
    include_children: bool = True,
) -> Optional[MonitorSnapshot]:
    """
    Take one instantaneous sample.
    NOTE: psutil cpu_percent(interval=None) is stateful per Process instance.
    We only use this helper for a quick snapshot, not for the main monitoring loop.
    """
    try:
        procs = ([ps_proc] + ps_proc.children(recursive=True)) if include_children else [ps_proc]
        rss_GB = sum(p.memory_info().rss for p in procs) / _BYTES_PER_GIB
        cpu_percent = sum(p.cpu_percent(interval=None) for p in procs)
        return MonitorSnapshot(timestamp=time.time(), rss_GB=rss_GB, cpu_percent=cpu_percent)
    except psutil.Error:
        return None


class BackgroundProcessMonitor:
    """Monitor a subprocess and optionally its descendants in a background thread."""

    def __init__(
        self,
        proc: Popen,
        *,
        refresh: float = 1.0,
        include_children: bool = True,
        idle_cpu_threshold_percent: float = 0.25,
        serial_cpu_threshold_percent: float = 125.0,
    ) -> None:
        self._refresh_interval_s = float(refresh)
        self._proc = proc
        self._sampler = _ProcessResourceSampler(
            psutil.Process(proc.pid),
            include_children=include_children,
            idle_threshold=float(idle_cpu_threshold_percent),
            serial_threshold=float(serial_cpu_threshold_percent),
        )
        self._stop = Event()
        self._lock = Lock()
        self._thread: Optional[Thread] = None
        self._last: Optional[MonitorSnapshot] = None

    def start(self) -> "BackgroundProcessMonitor":
        if self.is_running():
            return self
        self._stop.clear()
        self.record()
        self._thread = Thread(target=self._run, name=f"proc-monitor-{self._proc.pid}", daemon=True)
        self._thread.start()
        return self

    def stop(self, *, join: bool = True, timeout: Optional[float] = 5.0) -> None:
        self._stop.set()
        if join and self._thread is not None:
            self._thread.join(timeout=timeout)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def last(self) -> Optional[MonitorSnapshot]:
        with self._lock:
            return self._last

    @property
    def mem_avr_GB(self) -> float:
        with self._lock:
            return self._sampler.average_rss / _BYTES_PER_GIB

    def record(self) -> None:
        with self._lock:
            try:
                rss, load = self._sampler.sample()
            except psutil.Error:
                # An externally managed subprocess may have already been reaped.
                return
            self._last = MonitorSnapshot(time.time(), rss / _BYTES_PER_GIB, load)

    def _run(self) -> None:
        try:
            while not self._stop.wait(self._refresh_interval_s):
                self.record()
                if self._proc.poll() is not None:
                    return
        finally:
            self.record()

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return self._sampler.stats()


def monitor_process_in_background(
    proc: Popen,
    *,
    refresh: float = 1.0,
    include_children: bool = True,
    idle_cpu_threshold_percent: float = 0.25,
    serial_cpu_threshold_percent: float = 125.0,
) -> BackgroundProcessMonitor:
    mon = BackgroundProcessMonitor(
        proc,
        refresh=refresh,
        include_children=include_children,
        idle_cpu_threshold_percent=idle_cpu_threshold_percent,
        serial_cpu_threshold_percent=serial_cpu_threshold_percent,
    )
    return mon.start()
