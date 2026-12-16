from . import *
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor, as_completed

from qcp_global_utils.pydantic.pydantic import myBaseModel

class job(myBaseModel):
    function: Callable
    args: List = []
    kwargs: dict ={}
class job(job):
    def run(self):
        return self.function( *self.args, **self.kwargs)

@val_cal
def spawn_workers(jobs:List[job], num_processes:int):
    """ Provide the job_list and this will be run in parallel """

    pool=mp.Pool(processes=num_processes)

    assert len(jobs)<=num_processes, f"More jobs than processes, batching system not implemented yet (think also about using queueing system)"
    Runs=[]
    for job in jobs:
        run=pool.apply_async(job.function, job.args, job.kwargs, error_callback=lambda e:None )
        Runs.append(run)
                
    finished_jobs=[]
    for run in Runs:
        out=run.get()
        finished_jobs+=[out]
    return finished_jobs



class JobQueue:
    """Reuse a bounded process pool across batches of picklable jobs."""

    @val_cal
    def __init__(self, number_of_workers: int = Field(default=1, ge=1)):
        self.number_of_workers = number_of_workers
        self._pool = None

    def __enter__(self):
        if self._pool is not None:
            raise RuntimeError("JobQueue is already active")
        self._pool = ProcessPoolExecutor(max_workers=self.number_of_workers)
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            self._pool.shutdown(wait=True)
        finally:
            self._pool = None

    @val_cal
    def run(self, jobs: List[job]) -> List:
        """Run a batch, returning results in input order or raising on failure."""
        if self._pool is None:
            raise RuntimeError("use JobQueue inside a with statement")
        if not jobs:
            return []

        results = [None] * len(jobs)
        indices = {
            self._pool.submit(task.function, *task.args, **task.kwargs): index
            for index, task in enumerate(jobs)
        }
        completed = as_completed(indices)
        try:
            from tqdm import tqdm
        except ModuleNotFoundError as exc:
            if exc.name != "tqdm":
                raise
        else:
            completed = tqdm(completed, total=len(jobs), dynamic_ncols=True)

        for future in completed:
            results[indices[future]] = future.result()
        return results


@val_cal
def make_queue(jobs: List[job], number_of_workers: int = Field(default=1, ge=1)) -> List:
    """Run a single batch in a process pool and return results in input order."""
    if not jobs:
        return []
    with JobQueue(number_of_workers=min(number_of_workers, len(jobs))) as queue:
        return queue.run(jobs)
