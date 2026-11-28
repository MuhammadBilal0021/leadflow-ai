"""Per-run events, cooperative cancellation and usage. Never redirects stdout."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
import threading
import time


class RunStopped(Exception):
    pass


@dataclass
class RunContext:
    emit: object = lambda event: None
    cancelled: threading.Event = field(default_factory=threading.Event)
    deadline: float = field(default_factory=lambda: time.monotonic() + 240)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    metrics: dict = field(default_factory=lambda: {
        "llm_requests": 0, "search_requests": 0, "search_credits": 0,
        "input_tokens": 0, "output_tokens": 0, "stage_seconds": {},
    })

    def check(self):
        if self.cancelled.is_set() or time.monotonic() >= self.deadline:
            raise RunStopped("Run cancelled or time limit reached.")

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
