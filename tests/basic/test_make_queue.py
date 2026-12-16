import multiprocessing as mp
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from functools import partial

import pytest

from qcp_global_utils.multi_processing import multi_processing as workers


def delayed_result(value, *, delay):
    time.sleep(delay)
    return value, os.getpid()


@pytest.fixture
def spawn_pool(monkeypatch):
    monkeypatch.setattr(
        workers, "ProcessPoolExecutor",
        partial(ProcessPoolExecutor, mp_context=mp.get_context("spawn")),
    )


def test_ordered_results_with_worker_budget(spawn_pool, monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    jobs = [
        workers.job(function=delayed_result, args=[index], kwargs={"delay": delay})
        for index, delay in enumerate([0.2, 0.01, 0.01, 0.01])
    ]
    results = workers.make_queue(jobs, number_of_workers=2)
    assert [value for value, pid in results] == list(range(4))
    assert 1 <= len({pid for value, pid in results}) <= 2
    assert all(pid != os.getpid() for value, pid in results)


def test_empty_jobs():
    assert workers.make_queue([]) == []
    with pytest.raises(ValueError):
        workers.make_queue([], number_of_workers=0)


def test_task_exception(spawn_pool):
    with pytest.raises(ValueError, match="invalid literal"):
        workers.make_queue([workers.job(function=int, args=["invalid"])])


def test_worker_exit(spawn_pool):
    with pytest.raises(BrokenProcessPool):
        workers.make_queue([workers.job(function=os._exit, args=[1])])


def test_context_reuses_worker_and_joins_on_failure(spawn_pool):
    get_pid = workers.job(function=os.getpid)
    invalid = workers.job(function=int, args=["invalid"])
    with pytest.raises(ValueError, match="invalid literal"):
        with workers.JobQueue(number_of_workers=1) as queue:
            assert queue.run([]) == []
            first_pid, = queue.run([get_pid])
            assert queue.run([get_pid]) == [first_pid]
            queue.run([invalid])
    assert first_pid not in {child.pid for child in mp.active_children()}
    with pytest.raises(RuntimeError, match="with statement"):
        queue.run([get_pid])


def test_nonempty_queue_without_tqdm(monkeypatch):
    monkeypatch.setitem(sys.modules, "tqdm", None)
    assert workers.make_queue([workers.job(function=abs, args=[-3])]) == [3]
