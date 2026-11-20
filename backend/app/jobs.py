"""Minimal in-process job runner with progress polling."""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

MAX_JOBS = 40


class JobCancelled(Exception):
    pass


class Job:
    def __init__(self, kind: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.status = "queued"
        self.total = 0
        self.done = 0
        self.current: str | None = None
        self.message = ""
        self.errors: list[str] = []
        self.result: dict | None = None
        self.cancel_requested = False
        self.created = time.time()
        self.updated = self.created
        self.finished: float | None = None
        self.stream: dict | None = None

    def check_cancelled(self) -> None:
        if self.cancel_requested:
            raise JobCancelled()

    def progress(self, done: int, total: int | None = None, current: str | None = None) -> None:
        self.done = done
        if total is not None:
            self.total = total
        self.current = current
        self.updated = time.time()

    def report_stream(self, update: dict) -> None:
        self.stream = update
        self.updated = time.time()

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "total": self.total,
            "done": self.done,
            "current": self.current,
            "message": self.message,
            "errors": self.errors,
            "result": self.result,
            "stream": self.stream,
            "created": self.created,
            "updated": self.updated,
            "finished": self.finished,
            "cancelRequested": self.cancel_requested,
        }


class Jobs:
    def __init__(self, workers: int = 2) -> None:
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="job")
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()
        self._pending = 0

    def has_active(self) -> bool:
        with self._lock:
            return self._pending > 0

    def submit(self, kind: str, work: Callable[[Job], dict | None]) -> Job:
        job = Job(kind)
        with self._lock:
            self._pending += 1
            self._jobs[job.id] = job
            self._order.append(job.id)
            while len(self._order) > MAX_JOBS:
                self._jobs.pop(self._order.pop(0), None)
        try:
            self._pool.submit(self._run, job, work)
        except RuntimeError:
            with self._lock:
                self._pending -= 1
            raise
        return job

    def _run(self, job: Job, work: Callable[[Job], dict | None]) -> None:
        job.status = "running"
        job.updated = time.time()
        try:
            job.check_cancelled()
            result = work(job)
            job.result = result
            job.status = "cancelled" if job.cancel_requested else "done"
        except JobCancelled:
            job.status = "cancelled"
            job.message = "cancelled"
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            job.status = "error"
            job.errors.append(f"{type(exc).__name__}: {exc}")
            job.errors.append(traceback.format_exc(limit=3))
        finally:
            job.updated = time.time()
            job.finished = job.updated
            with self._lock:
                self._pending -= 1

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> Job | None:
        job = self.get(job_id)
        if job is not None and job.status in {"queued", "running"}:
            job.cancel_requested = True
            job.updated = time.time()
        return job
