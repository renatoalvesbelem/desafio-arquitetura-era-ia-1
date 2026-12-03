import threading
import uuid
from dataclasses import replace

from .ports import ReportJob, ReportJobs


class InMemoryReportJobs(ReportJobs):
    def __init__(self):
        self._jobs: dict[str, ReportJob] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = ReportJob(state="pending")
        return job_id

    def get(self, job_id: str) -> ReportJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return replace(job) if job else None

    def progress(self, job_id: str, done: int, total: int) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.state, job.done, job.total = "running", done, total

    def finish(self, job_id: str, result: object) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.state, job.result = "done", result

    def fail(self, job_id: str, reason: str) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.state, job.reason = "failed", reason
