"""Shared state. Loops communicate only through these objects."""
import asyncio
import itertools
import re
import time
from dataclasses import dataclass, field
from typing import Any

now = time.perf_counter


@dataclass
class Frame:
    seq: int
    ts: float
    image: Any            # desktop-specific handle; encoded to JPEG only if the model needs it
    changed: bool = True


class LatestSlot:
    """A queue of length one. Writers overwrite, so a slow reader never builds a backlog."""

    def __init__(self):
        self.frame: Frame | None = None
        self.written = self.dropped = 0
        self._read = True

    def put(self, frame: Frame):
        if not self._read:
            self.dropped += 1
        self.frame, self._read = frame, False
        self.written += 1

    def get(self) -> Frame | None:
        self._read = True
        return self.frame


def normalise(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


DANGLING = set("a an the to and or then for about in on of with my this that no wait actually open click "
               "press type write search go start close scroll please can you".split())


def unfinished(text: str) -> bool:
    """True if more words are clearly coming: "open", "search for", "click the"."""
    words = normalise(text).split()
    return bool(words) and words[-1] in DANGLING


@dataclass(frozen=True)
class Intent:
    """What the user wants. Any change in wording makes a new version."""
    version: int = 0
    text: str = ""
    previous: str = ""        # the instruction this one follows or corrects
    changed_at: float = 0.0   # when the wording last changed = our estimate of end of speech


@dataclass
class Element:
    id: int
    role: str
    label: str
    x: float
    y: float
    w: float
    h: float
    ref: Any = None

    @property
    def centre(self):
        return self.x + self.w / 2, self.y + self.h / 2


_batch = itertools.count(1)


def new_batch() -> int:
    return next(_batch)


@dataclass
class Planned:
    """An action plus everything needed to decide later whether it is still valid."""
    action: dict
    version: int
    batch: int
    frame: Frame | None
    target: Element | None = None
    result: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())
