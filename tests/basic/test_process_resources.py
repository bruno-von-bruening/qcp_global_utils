import subprocess
import sys
import time

import psutil
import pytest

from qcp_global_utils.shell_processes import process_resources
from qcp_global_utils.shell_processes.monitor_ressources import monitor_process_in_background
from qcp_global_utils.shell_processes.process_resources import ProcessResourceUsage, monitor_process_resources


def test_short_phases_are_independent_and_sample_on_error():
    with monitor_process_resources(interval=60) as first:
        pass
    with pytest.raises(RuntimeError, match="phase failed"):
        with monitor_process_resources(interval=60) as second:
            raise RuntimeError("phase failed")
    assert first is not second
    for usage in (first, second):
        report = ProcessResourceUsage.model_validate(usage)
        assert report.model_dump() == usage
        assert usage["samples"] == 2
        assert usage["peak_rss_bytes"] >= usage["average_rss_bytes"] > 0
        assert usage["peak_cpu_percent"] + 1e-9 >= usage["average_cpu_percent"] >= 0
        assert usage["cpu_seconds"] >= 0
        assert usage["wall_seconds"] < 60
        assert usage["real_time"] == usage["wall_seconds"]
        assert usage["clocked_time"] == pytest.approx(usage["real_time"])
        assert sum(usage["time_ratios"].values()) == pytest.approx(1)
        assert usage["peak_memory"] == usage["peak_rss_bytes"] / 1024 ** 3
        assert usage["avr_memory"] == usage["average_rss_bytes"] / 1024 ** 3


@pytest.mark.parametrize(
    ("user_seconds", "system_seconds", "category"),
    [(0, 0, "idle"), (0.125, 0.0625, "serial"), (0.25, 0.125, "parallel")],
)
def test_psi4_report_for_a_single_subsecond_interval(monkeypatch, user_seconds, system_seconds, category):
    snapshots = iter([(1.0, 2.0, 0, 0, 1024), (1.0 + user_seconds, 2.0 + system_seconds, 0, 0, 2048)])
    timestamps = iter([1.0, 1.25])
    monkeypatch.setattr(process_resources, "_process_tree_snapshot", lambda *args: next(snapshots))
    monkeypatch.setattr(process_resources, "time", type("Clock", (), {"perf_counter": timestamps.__next__}))
    with monitor_process_resources(interval=60) as usage:
        pass

    assert usage["time_ratios"] == {name: float(name == category) for name in ("idle", "serial", "parallel")}
    assert usage["times"][category] == {"user": user_seconds, "system": system_seconds, "total": 0.25}
    user_load = 400 * user_seconds
    system_load = 400 * system_seconds
    total_load = user_load + system_load
    assert usage["avr_loads"][category] == {"user": user_load, "system": system_load, "total": total_load}
    assert usage["max_loads"] == {"cpu_user": user_load, "cpu_system": system_load, "cpu_total": total_load}
    assert usage["cpu_seconds"] == user_seconds + system_seconds
    assert usage["peak_cpu_percent"] == usage["average_cpu_percent"] == total_load


@pytest.mark.skipif(process_resources.resource is None, reason="requires waited-child accounting")
def test_counts_cpu_of_child_spawned_and_reaped_between_samples():
    worker = "import time\nstart=time.process_time()\nwhile time.process_time()-start < 0.04: pass"
    with monitor_process_resources(interval=60) as usage:
        subprocess.run([sys.executable, "-c", worker], check=True)

    assert usage["samples"] == 2
    assert usage["cpu_seconds"] >= 0.04
    assert usage["avr_loads"]["serial"]["user"] > 0


def test_samples_descendant_memory_and_cpu():
    worker = """
import sys, time
memory = bytearray(32 * 1024 ** 2)
start = time.process_time()
while time.process_time() - start < 0.1:
    pass
print('ready', flush=True)
sys.stdin.read()
"""
    parent_rss = psutil.Process().memory_info().rss
    with monitor_process_resources(interval=0.01) as usage:
        with subprocess.Popen([sys.executable, "-c", worker], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as child:
            try:
                assert child.stdout.readline() == b"ready\n"
                time.sleep(0.05)
            finally:
                child.stdin.close()
    assert usage["samples"] > 2
    assert usage["peak_rss_bytes"] >= parent_rss + 30 * 1024 ** 2
    assert usage["cpu_seconds"] >= 0.09


def test_background_monitor_reports_only_the_subprocess():
    worker = """\
import sys, time
sys.stdin.readline()
memory = bytearray(32 * 1024 ** 2)
start = time.process_time()
while time.process_time() - start < 0.06:
    pass
print("ready", flush=True)
sys.stdin.read()
"""
    with subprocess.Popen([sys.executable, "-c", worker], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as child:
        monitor = monitor_process_in_background(child, refresh=60, include_children=False)
        try:
            child.stdin.write("start\n")
            child.stdin.flush()
            assert child.stdout.readline() == "ready\n"
            monitor.stop()
            stats = ProcessResourceUsage.model_validate(monitor.stats())
            assert stats.samples == 2
            assert stats.cpu_seconds >= 0.05
            assert stats.peak_rss_bytes == psutil.Process(child.pid).memory_info().rss
            assert stats.avr_memory == monitor.mem_avr_GB
            assert monitor.last().rss_GB == stats.peak_memory
            assert not monitor.is_running()
        finally:
            monitor.stop()
            child.stdin.close()


@pytest.mark.parametrize("interval", [0, -1, float("nan"), float("inf")])
def test_invalid_interval(interval):
    with pytest.raises(ValueError):
        with monitor_process_resources(interval):
            pass
