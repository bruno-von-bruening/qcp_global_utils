"""Measure resource usage for a phase executed by the current process."""

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import psutil

from .resource_report import ProcessResourceUsage as ProcessResourceUsage

try:
    import resource
except ImportError:  # Windows has no getrusage.
    resource = None


_CLASSES = ("idle", "serial", "parallel")
_BYTES_PER_GIB = 1024 ** 3


def _process_tree_snapshot(root, observed_children, include_children):
    current_process = resource is not None and root.pid == os.getpid()
    child_user = child_system = 0.0
    if current_process:
        own = resource.getrusage(resource.RUSAGE_SELF)
        user, system = own.ru_utime, own.ru_stime
        if include_children:
            reaped = resource.getrusage(resource.RUSAGE_CHILDREN)
            child_user, child_system = reaped.ru_utime, reaped.ru_stime
    else:
        own = root.cpu_times()
        user, system = own.user, own.system
        if include_children:
            child_user = getattr(own, "children_user", 0.0)
            child_system = getattr(own, "children_system", 0.0)

    rss = root.memory_info().rss
    if not include_children:
        return user, system, child_user, child_system, rss

    for child in root.children(recursive=True):
        try:
            with child.oneshot():
                child_rss = child.memory_info().rss
                cpu = child.cpu_times()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        rss += child_rss
        if resource is not None:
            child_user += cpu.user + getattr(cpu, "children_user", 0.0)
            child_system += cpu.system + getattr(cpu, "children_system", 0.0)
        else:
            # Process identity includes creation time, which protects against PID reuse.
            observed_children[child] = (cpu.user, cpu.system)
    if resource is None:
        child_user = sum(cpu[0] for cpu in observed_children.values())
        child_system = sum(cpu[1] for cpu in observed_children.values())
    return user, system, child_user, child_system, rss


class _ProcessResourceSampler:
    """Sample one process tree and accumulate CPU and RSS measurements."""

    def __init__(self, root, *, include_children=True, idle_threshold=0.25, serial_threshold=125.0):
        self.root = root
        self.include_children = include_children
        self.idle_threshold = idle_threshold
        self.serial_threshold = serial_threshold
        self.times = {category: dict(user=0.0, system=0.0, total=0.0) for category in _CLASSES}
        self.max_loads = dict(cpu_user=0.0, cpu_system=0.0, cpu_total=0.0)
        self.sum_rss = self.peak_rss = self.samples = 0
        self.started = self.previous_time = None
        self.previous_user = self.previous_system = 0.0
        self.child_user_high = self.child_system_high = 0.0
        self.observed_children = {}

    def sample(self):
        now = time.perf_counter()
        user, system, child_user, child_system, rss = _process_tree_snapshot(
            self.root, self.observed_children, self.include_children
        )

        # Keep CPU counted once as a child moves from live to waited-child counters.
        self.child_user_high = max(self.child_user_high, child_user)
        self.child_system_high = max(self.child_system_high, child_system)
        user += self.child_user_high
        system += self.child_system_high

        load_total = 0.0
        if self.previous_time is None:
            self.started = now
        elif now > self.previous_time:
            delta_user = max(0.0, user - self.previous_user)
            delta_system = max(0.0, system - self.previous_system)
            duration = now - self.previous_time
            load_user = 100 * delta_user / duration
            load_system = 100 * delta_system / duration
            load_total = load_user + load_system
            if load_total < self.idle_threshold:
                category = self.times["idle"]
            elif load_total <= self.serial_threshold:
                category = self.times["serial"]
            else:
                category = self.times["parallel"]
            category["user"] += delta_user
            category["system"] += delta_system
            category["total"] += duration
            self.max_loads["cpu_user"] = max(self.max_loads["cpu_user"], load_user)
            self.max_loads["cpu_system"] = max(self.max_loads["cpu_system"], load_system)
            self.max_loads["cpu_total"] = max(self.max_loads["cpu_total"], load_total)

        self.previous_user = max(self.previous_user, user)
        self.previous_system = max(self.previous_system, system)
        self.previous_time = now
        self.sum_rss += rss
        self.peak_rss = max(self.peak_rss, rss)
        self.samples += 1
        return rss, load_total

    @property
    def average_rss(self):
        return self.sum_rss / self.samples if self.samples else 0.0

    def stats(self):
        wall_seconds = self.previous_time - self.started if self.started is not None else 0.0
        cpu_seconds = sum(category["user"] + category["system"] for category in self.times.values())
        clocked_time = sum(category["total"] for category in self.times.values())
        avr_loads = {}
        for name, category in self.times.items():
            duration = category["total"]
            user = 100 * category["user"] / duration if duration else 0.0
            system = 100 * category["system"] / duration if duration else 0.0
            avr_loads[name] = dict(user=user, system=system, total=user + system)
        return dict(
            wall_seconds=wall_seconds,
            cpu_seconds=cpu_seconds,
            average_cpu_percent=100 * cpu_seconds / wall_seconds if wall_seconds else 0.0,
            peak_cpu_percent=self.max_loads["cpu_total"],
            average_rss_bytes=self.average_rss,
            peak_rss_bytes=self.peak_rss,
            samples=self.samples,
            times={name: category.copy() for name, category in self.times.items()},
            time_ratios={
                name: category["total"] / wall_seconds if wall_seconds else 0.0
                for name, category in self.times.items()
            },
            avr_loads=avr_loads,
            max_loads=self.max_loads.copy(),
            real_time=wall_seconds,
            clocked_time=clocked_time,
            peak_memory=self.peak_rss / _BYTES_PER_GIB,
            avr_memory=self.average_rss / _BYTES_PER_GIB,
        )


@contextmanager
def monitor_process_resources(interval: float = 0.1):
    """Yield a dictionary populated on exit, including when the body raises.

    wall_seconds measures elapsed time. cpu_seconds includes process CPU and
    descendant CPU available to the sampler. peak_rss_bytes is the largest sampled sum of
    resident memory across the tree (shared pages can count more than once).
    average_rss_bytes is the arithmetic mean of the RSS samples. CPU percentages
    count one busy core as 100%. average_cpu_percent is time-weighted and
    peak_cpu_percent is the largest interval average. Sampling includes monitor
    overhead. samples counts entry, periodic and exit observations. On Unix,
    CPU accounting includes children spawned and waited for between samples.
    RSS peaks between observations can be missed.

    Psi4-compatible time_ratios, times, avr_loads and max_loads summarize the
    same intervals. Below 0.25% CPU is idle and above 125% CPU is parallel.
    Category averages are weighted by interval duration. real_time and
    clocked_time are seconds. peak_memory and avr_memory are in GiB.
    Call ProcessResourceUsage.model_validate(usage) after exit for the typed report.
    """
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("interval must be positive and finite")

    sampler = _ProcessResourceSampler(psutil.Process())
    stopped = Event()
    usage = {}

    def sample_periodically():
        while not stopped.wait(interval):
            sampler.sample()

    sampler.sample()
    with ThreadPoolExecutor(max_workers=1) as executor:
        background = executor.submit(sample_periodically)
        try:
            yield usage
        finally:
            stopped.set()
            background.result()
            sampler.sample()
            usage.update(sampler.stats())
