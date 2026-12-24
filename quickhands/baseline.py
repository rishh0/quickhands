"""The traditional loop: wait for the full instruction, then screenshot -> think -> act -> repeat.
Same model, prompt, screenshot size, element list and safety rules as the agent."""
import asyncio

from . import safety
from .agent import describe, parse_actions
from .config import Config
from .state import Frame, Intent, Planned, new_batch, now

SETTLE = 0.5   # fixed sleep after each action, common in sequential agents


class Baseline:
    def __init__(self, desktop, brain, cfg: Config, trace, one_action=True):
        self.desktop, self.brain, self.cfg, self.trace = desktop, brain, cfg, trace
        self.one_action = one_action      # classic loop: one action per screenshot
        self.calls = 0

    async def run_instruction(self, text: str, speech_end: float) -> bool:
        await asyncio.sleep(max(0, speech_end + self.cfg.commit_ms / 1000 - now()))
        intent, history, note = Intent(1, text, "", speech_end), [], ""
        for step in range(self.cfg.max_steps):
            image, _ = await asyncio.to_thread(self.desktop.grab)
            frame = Frame(step, now(), image)
            elements = await asyncio.to_thread(self.desktop.elements)
            look = self.brain.wants_image(elements, note)
            jpeg = await asyncio.to_thread(self.desktop.encode, image) if look else None
            prompt = self.brain.prompt(intent, elements, self.desktop.front_app(), history, note)
            self.calls += 1
            self.trace("infer", "request", version=1, step=step)
            actions = [a async for a in parse_actions(self.brain.stream(prompt, jpeg))]
            self.trace("infer", "response_end", version=1, usage=self.brain.usage, actions=len(actions))
            todo = [a for a in actions if a["a"] not in ("done", "look")]
            finished = any(a["a"] == "done" for a in actions) or (
                bool(todo) and not any(a["a"] == "look" for a in actions))
            if self.one_action and len(todo) > 1:
                todo, finished = todo[:1], False
            note, by_id = "", {e.id: e for e in elements}
            for action in todo:
                plan = Planned(action, 1, new_batch(), frame, by_id.get(action.get("id")))
                if action["a"] == "click" and not plan.target:
                    note = "That element id does not exist."
                    break
                label = plan.target.label if plan.target else ""
                if reason := safety.check(action, label, self.desktop.front_app()):
                    self.trace("execute", "dropped", action=action, result=f"blocked: {reason}")
                    return False
                where, problem = await asyncio.to_thread(self.desktop.locate, plan)
                if problem:
                    note = problem
                    break
                self.trace("execute", "start", version=1, action=action)
                await asyncio.to_thread(self.desktop.perform, action, where, lambda: False)
                self.trace("execute", "acted", version=1, action=action, result="ok")
                history.append(describe(action, label))
                await asyncio.sleep(SETTLE)
            if finished and not note:
                self.trace("infer", "done", version=1, steps=step + 1)
                return True
        return False
