"""Per-run events, cooperative cancellation and usage. Never redirects stdout."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
import threading
import time


class RunStopped(Exception):
    pass


class TimeBudgetExceeded(Exception):
    """Not enough run time remains to start more provider work; callers degrade gracefully."""


@dataclass
class RunContext:
    emit: object = lambda event: None
    cancelled: threading.Event = field(default_factory=threading.Event)
    deadline: float = field(default_factory=lambda: time.monotonic() + 240)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    metrics: dict = field(default_factory=lambda: {
        "llm_requests": 0, "search_requests": 0, "search_credits": 0, "page_reads": 0,
        "input_tokens": 0, "output_tokens": 0, "stage_seconds": {},
    })

    def check(self):
        if self.cancelled.is_set() or time.monotonic() >= self.deadline:
            raise RunStopped("Run cancelled or time limit reached.")

    def time_left(self):
        return self.deadline - time.monotonic()

    def wait(self, seconds):
        """Sleep, but wake on cancellation and never past the run deadline."""
        self.cancelled.wait(max(0.0, min(seconds, self.time_left())))

    def metrics_snapshot(self):
        with self.lock:
            snapshot = dict(self.metrics)
            snapshot["stage_seconds"] = dict(self.metrics["stage_seconds"])
            return snapshot


current_run: ContextVar[RunContext | None] = ContextVar("current_run", default=None)


def check_run():
    context = current_run.get()
    if context:
        context.check()


def time_left():
    context = current_run.get()
    return context.time_left() if context else float("inf")


def require_time(seconds):
    """Raise TimeBudgetExceeded when less than `seconds` remain before the run deadline."""
    check_run()
    if time_left() < seconds:
        raise TimeBudgetExceeded(f"Less than {seconds:.0f}s of run time left")


def emit(event):
    check_run()
    context = current_run.get()
    if context:
        context.emit(event)


def count_usage(**values):
    context = current_run.get()
    if context:
        with context.lock:
            for key, value in values.items():
                context.metrics[key] += value or 0


def run_bounded(items, fn, max_workers=4):
    if not items:
        return []
    check_run()
    if len(items) == 1 or max_workers <= 1:
        return [fn(item) for item in items]
    workers = min(max_workers, len(items))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(copy_context().run, fn, item) for item in items]
        results = []
        for future in futures:
            check_run()
            results.append(future.result())
        return results
