"""The four loops. None of them waits for another to finish its work."""
import asyncio
import json

from . import safety
from .config import Config
from .state import Frame, Intent, LatestSlot, Planned, new_batch, normalise, now, unfinished
from .trace import Trace

STOP = {"stop", "stop stop", "cancel", "stop it", "cancel that", "never mind", "nevermind"}


class Agent:
    def __init__(self, desktop, brain, cfg: Config | None = None, trace: Trace | None = None):
        self.desktop, self.brain = desktop, brain
        self.cfg, self.trace = cfg or Config(), trace or Trace()
        self.frames = LatestSlot()
        self.intent = Intent()
        self.history: list[str] = []
        self.queue: asyncio.Queue[Planned] = asyncio.Queue()
        self.wake = asyncio.Event()
        self.idle = asyncio.Event()
        self.idle.set()
        self.inflight: asyncio.Task | None = None
        self.bad_batches: set[int] = set()
        self.last_change = 0.0
        self.scene = (-1, 0.0, [])     # (change count, time, elements) of the last accessibility read
        self.changes = 0
        self.calls = 0

    # ---------------------------------------------------------------- observe
    async def observe_loop(self):
        seq, period = 0, 1 / self.cfg.fps
        while True:
            start = now()
            image, changed = await asyncio.to_thread(self.desktop.grab)
            seq += 1
            self.frames.put(Frame(seq, start, image, changed))
            if changed:
                self.changes += 1
                self.last_change = now()
            await asyncio.sleep(max(0, period - (now() - start)))

    async def elements(self):
        """Reuse the last accessibility read only if it is recent and no pixels moved since. Safari
        fills in a page's tree some time after drawing it, so unchanged pixels alone prove nothing."""
        if self.scene[0] != self.changes or now() - self.scene[1] > 0.5:
            at, when = self.changes, now()
            self.scene = (at, when, await asyncio.to_thread(self.desktop.elements))
        return self.scene[2]

    # ----------------------------------------------------------------- listen
    def hear(self, text: str):
        """Called with every partial transcript. Returns immediately."""
        norm = normalise(text)
        if not norm or norm == normalise(self.intent.text):
            return
        old = self.intent
        # A growing sentence is the same instruction; anything else follows or corrects the old one.
        growing = norm.startswith(normalise(old.text)) or normalise(old.text).startswith(norm)
        previous = old.previous if growing else (old.text or old.previous)
        if not growing and self.idle.is_set():
            self.history.clear()
        stop = norm in STOP
        self.intent = Intent(old.version + 1, "" if stop else text.strip(), "" if stop else previous, now())
        self.trace("listen", "stop" if stop else "intent", version=self.intent.version, text=text.strip())
        if self.inflight and not self.inflight.done():
            self.inflight.cancel()
            self.trace("infer", "cancelled", version=old.version)
        if stop:
            self.idle.set()
        else:
            self.idle.clear()
            self.wake.set()

    async def stable(self, version: int, ms: int) -> bool:
        """Wait until the wording has been still for `ms`. False if it changed meanwhile."""
        while self.intent.version == version:
            left = self.intent.changed_at + ms / 1000 - now()
            if left <= 0:
                return True
            await asyncio.sleep(min(left, 0.03))
        return False

    # ------------------------------------------------------------------ infer
    async def infer_loop(self):
        while True:
            await self.wake.wait()
            self.wake.clear()
            intent = self.intent
            if not intent.text:
                continue
            wait = self.cfg.speculate_ms if self.cfg.speculative else self.cfg.commit_ms
            if unfinished(intent.text):
                wait = self.cfg.unfinished_ms
            if not await self.stable(intent.version, wait):
                continue
            self.inflight = asyncio.create_task(self.pursue(intent))
            await asyncio.wait({self.inflight})
            if not self.inflight.cancelled() and (err := self.inflight.exception()):
                self.trace("infer", "error", error=f"{type(err).__name__}: {str(err)[:300]}")
            if self.intent.version == intent.version:
                self.idle.set()

    async def pursue(self, intent: Intent):
        note, looks = "", 0
        for step in range(self.cfg.max_steps):
            if self.calls >= self.cfg.max_calls:
                self.trace("infer", "budget_reached", calls=self.calls)
                return
            elements = await self.elements()
            frame = self.frames.get()
            seen = self.changes
            results, done = await self.think(intent, frame, elements, step, note)
            if done and all(r == "ok" for r in results):
                self.trace("infer", "done", version=intent.version, steps=step + 1)
                return
            if any(r.startswith("blocked") for r in results):
                self.trace("infer", "gave_up", reason=[r for r in results if r != "ok"][0])
                return
            failed = [r for r in results if r != "ok"]
            note = f"Your last plan was interrupted: {failed[0]}. Look again." if failed else ""
            if not results and not done:       # the model asked to look without doing anything
                looks += 1
                if looks > 2:
                    self.trace("infer", "gave_up", reason="cannot find what was asked for")
                    return
                note = "Nothing changed since you last looked. A screenshot is attached: act on it, or reply done and say why not."
            if failed:
                self.scene = (-1, 0.0, [])      # what we knew was wrong; do not trust the cache
            else:
                await self.settle(seen)

    async def think(self, intent, frame, elements, step, note):
        self.calls += 1
        batch, by_id = new_batch(), {e.id: e for e in elements}
        self.trace("infer", "request", version=intent.version, step=step,
                   frame_age_ms=round((now() - frame.ts) * 1000) if frame else None, elements=len(elements))
        prompt = self.brain.prompt(intent, elements, self.desktop.front_app(), self.history, note)
        look = frame and self.brain.wants_image(elements, note)
        jpeg = await asyncio.to_thread(self.desktop.encode, frame.image) if look else None
        plans, held, done, look_again, first = [], [], False, False, True
        async for action in parse_actions(self.brain.stream(prompt, jpeg)):
            if first:
                self.trace("infer", "first_action", version=intent.version, action=action)
                first = False
            if action["a"] == "done":
                done = True
                self.trace("infer", "says", text=action.get("say", ""))
                continue
            if action["a"] == "look":
                look_again = True
                continue
            plan = Planned(action, intent.version, batch, frame, by_id.get(action.get("id")))
            plans.append(plan)
            (self.queue.put_nowait if self.cfg.streaming else held.append)(plan)
        for plan in held:
            self.queue.put_nowait(plan)
        self.trace("infer", "response_end", version=intent.version, actions=len(plans), usage=self.brain.usage)
        # A plan that does not ask to look again is complete. Asking the model once more here made it
        # repeat its last click.
        return [await p.result for p in plans], done or (bool(plans) and not look_again)

    async def settle(self, seen: int):
        """Wait for the screen to react and then go quiet, instead of a fixed sleep."""
        end = now() + self.cfg.settle_max_ms / 1000
        while now() < end:
            if self.changes > seen and now() - self.last_change > self.cfg.settle_quiet_ms / 1000:
                return
            await asyncio.sleep(0.02)

    # ---------------------------------------------------------------- execute
    async def execute_loop(self):
        while True:
            plan = await self.queue.get()
            try:
                result = await self.execute(plan)
            except Exception as err:
                result = f"error: {type(err).__name__}: {err}"
            if result != "ok":
                self.bad_batches.add(plan.batch)
            self.trace("execute", "acted" if result == "ok" else "dropped",
                       version=plan.version, action=plan.action, result=result)
            if not plan.result.done():
                plan.result.set_result(result)

    async def execute(self, plan: Planned) -> str:
        action = plan.action
        if plan.batch in self.bad_batches:
            return "skipped: an earlier action in this plan failed"
        early = action["a"] in safety.SAFE_EARLY
        if not await self.stable(plan.version, self.cfg.commit_safe_ms if early else self.cfg.commit_ms):
            return "stale: the instruction changed"
        if action["a"] == "click" and plan.target is None:
            return f"unknown element id {action.get('id')}"
        front = await asyncio.to_thread(self.desktop.front_app)
        label = plan.target.label if plan.target else ""
        if reason := safety.check(action, label, front):
            return f"blocked: {reason}"
        # Last look at the target, in the moment before acting.
        where, problem = await asyncio.to_thread(self.desktop.locate, plan)
        if problem:
            return f"target changed: {problem}"
        if self.intent.version != plan.version:
            return "stale: the instruction changed"
        self.trace("execute", "start", version=plan.version, action=action)
        finished = await asyncio.to_thread(
            self.desktop.perform, action, where, lambda: self.intent.version != plan.version)
        self.history.append(describe(action, label) + ("" if finished else " (interrupted)"))
        return "ok" if finished else "stale: interrupted midway"

    # -------------------------------------------------------------------- run
    async def run(self, *extra):
        loops = [self.observe_loop(), self.infer_loop(), self.execute_loop(), *extra]
        tasks = [asyncio.create_task(c) for c in loops]
        try:
            finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in finished:
                t.result()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.trace("observe", "summary", frames=self.frames.written, dropped=self.frames.dropped,
                       model_calls=self.calls)


def describe(action: dict, label: str = "") -> str:
    rest = ", ".join(str(v) for k, v in action.items() if k not in ("a", "id"))
    return f"{action['a']} {rest}{' on ' + label if label else ''}".strip()


async def parse_actions(chunks):
    """Yield each action as soon as its closing brace arrives, while the model is still writing.
    Tolerates code fences, prose, and objects that are not on separate lines."""
    buffer, decoder = "", json.JSONDecoder()
    async for chunk in chunks:
        buffer += chunk
        while (start := buffer.find("{")) >= 0:
            try:
                action, end = decoder.raw_decode(buffer, start)
            except json.JSONDecodeError:
                newline = buffer.find("\n", start)
                if newline < 0:
                    break                       # incomplete: wait for more text
                buffer = buffer[newline + 1:]   # a full line that is not JSON: skip it
                continue
            buffer = buffer[end:]
            if isinstance(action, dict) and isinstance(action.get("a"), str):
                yield action
