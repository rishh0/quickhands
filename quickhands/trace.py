"""Every event goes to a JSONL file. Benchmarks and the timeline are computed from it."""
import json
import time
from pathlib import Path

from .state import now


class Trace:
    def __init__(self, path: str | None = None, echo: bool = False):
        self.events: list[dict] = []
        self.echo, self.t0 = echo, now()
        self.file = None
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.file = open(path, "w")

    def __call__(self, loop: str, event: str, **data):
        e = {"t": round(now() - self.t0, 4), "loop": loop, "event": event, **data}
        self.events.append(e)
        if self.file:
            self.file.write(json.dumps(e, default=str) + "\n")
            self.file.flush()
        if self.echo:
            extra = " ".join(f"{k}={v}" for k, v in data.items())
            print(f"{e['t']:8.2f}s {loop:>7} | {event:<16} {extra}", flush=True)

    def of(self, event: str) -> list[dict]:
        return [e for e in self.events if e["event"] == event]


def run_path(name: str) -> str:
    return f"runs/{time.strftime('%Y%m%d-%H%M%S')}-{name}.jsonl"
