"""The four problems from the challenge, each reproduced on purpose. No API calls."""
import asyncio

import pytest

from quickhands import safety
from quickhands.agent import Agent, parse_actions
from quickhands.brain import FakeBrain
from quickhands.config import Config
from quickhands.fake import FakeDesktop
from quickhands.listen import replay

DONE = '{"a":"done","say":"ok"}'
FAST = dict(speculate_ms=40, commit_safe_ms=60, commit_ms=120, settle_max_ms=200, settle_quiet_ms=40)


DEFAULTS = {k: getattr(Config, k) for k in FAST}


class Rig:
    def __init__(self, desktop, script, **cfg):
        delays = {k: cfg.pop(k) for k in ("first_token", "per_line") if k in cfg}
        self.desk, self.brain = desktop, FakeBrain(script, **delays)
        self.agent = Agent(desktop, self.brain, Config(**{**FAST, **cfg}))

    async def __aenter__(self):
        self.task = asyncio.create_task(self.agent.run())
        await asyncio.sleep(0.05)
        return self

    async def __aexit__(self, *_):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def finish(self):
        await asyncio.wait_for(self.agent.idle.wait(), 5)


# 1. back pressure ---------------------------------------------------------
async def test_slow_model_gets_newest_frame_and_no_backlog():
    desk = FakeDesktop(items={"A": (0, 0)})
    async with Rig(desk, [['{"a":"key","keys":"tab"}', '{"a":"look"}'], [DONE]], first_token=0.5) as r:
        r.agent.hear("do it")
        await r.finish()
        assert r.agent.frames.dropped > 10
        assert all(e["frame_age_ms"] < 150 for e in r.agent.trace.of("request"))


# 2. the UI changes while the click is being generated ----------------------
async def test_moved_button_is_clicked_at_its_new_place():
    desk = FakeDesktop(items={"Play": (100, 100)})
    desk.before_act = lambda d: d.change(Play=(400, 300))
    async with Rig(desk, [['{"a":"click","id":1}', DONE]]) as r:
        r.agent.hear("press play")
        await r.finish()
    assert desk.done == [("click", (405, 305))]


async def test_vanished_button_is_not_clicked_and_model_looks_again():
    desk = FakeDesktop(items={"Play": (100, 100)})

    def swap(d):
        d.items.clear()
        d.change(Resume=(100, 100))      # a different button in the very same place
    desk.before_act = swap
    async with Rig(desk, [['{"a":"click","id":1}', '{"a":"key","keys":"enter"}', DONE],
                          ['{"a":"click","id":1}', DONE]]) as r:
        r.agent.hear("press play")
        await r.finish()
        assert "target changed" in r.agent.trace.of("dropped")[0]["result"]
        assert "skipped" in r.agent.trace.of("dropped")[1]["result"]   # rest of the broken plan
        assert "Look again" in r.brain.prompts[1] and "Resume" in r.brain.prompts[1]
    assert desk.done == [("click", (105, 105))]


# 3. the instruction changes ------------------------------------------------
async def test_change_mid_sentence_never_runs_the_old_plan():
    def script(prompt, _):
        said = prompt.split("Instruction: ")[-1]
        app = "Safari" if "safari" in said else "Notes"
        return [f'{{"a":"open_app","app":"{app}"}}', DONE]
    desk = FakeDesktop()
    async with Rig(desk, script, first_token=0.03) as r:
        await replay(r.agent.hear, ["open", "notes", "no", "wait", "safari"], wps=20)
        await r.finish()
    assert desk.done == [("open_app", "Safari")]


async def test_change_during_generation_cancels_the_request():
    def script(prompt, _):
        return ['{"a":"open_app","app":"%s"}' % ("Safari" if "safari" in prompt else "Notes"), DONE]
    desk = FakeDesktop()
    async with Rig(desk, script, first_token=0.4) as r:
        r.agent.hear("open notes")
        await asyncio.sleep(0.2)
        r.agent.hear("actually open safari")
        await r.finish()
        assert r.agent.trace.of("cancelled")
    assert desk.done == [("open_app", "Safari")]


async def test_stop_interrupts_typing_mid_word():
    desk = FakeDesktop(app="Notes")
    desk.char_delay = 0.03
    async with Rig(desk, [['{"a":"type","text":"a very long sentence that should not finish"}', DONE]]) as r:
        r.agent.hear("write a long sentence")
        await asyncio.sleep(0.5)
        r.agent.hear("stop")
        await asyncio.sleep(0.1)
        so_far = desk.typed
        await asyncio.sleep(0.2)
        assert 0 < len(so_far) < 40 and desk.typed == so_far
        assert len(r.brain.prompts) == 1     # stop never needs the model


# 4. awareness without spending ---------------------------------------------
async def test_idle_agent_watches_but_makes_no_calls():
    desk = FakeDesktop(items={"A": (0, 0)})
    async with Rig(desk, []) as r:
        for i in range(10):
            desk.change(A=(i, i))
            await asyncio.sleep(0.03)
        assert r.agent.changes >= 5 and r.agent.calls == 0


async def test_call_budget_is_a_hard_limit():
    desk = FakeDesktop()
    async with Rig(desk, lambda *_: ['{"a":"key","keys":"tab"}', '{"a":"look"}'], max_calls=3, first_token=0.01) as r:
        r.agent.hear("loop forever")
        await r.finish()
        assert r.agent.calls == 3 and r.agent.trace.of("budget_reached")


# speed ----------------------------------------------------------------------
async def test_first_action_runs_before_the_reply_is_finished():
    desk = FakeDesktop(app="Notes")
    async with Rig(desk, [['{"a":"open_app","app":"Notes"}', '{"a":"key","keys":"cmd+n"}', DONE]],
                   per_line=0.2) as r:
        r.agent.hear("new note")
        await r.finish()
        assert r.agent.trace.of("start")[0]["t"] < r.agent.trace.of("response_end")[0]["t"]


async def test_model_starts_before_the_action_is_allowed():
    desk = FakeDesktop(app="Notes")
    async with Rig(desk, [['{"a":"key","keys":"tab"}', DONE]], first_token=0.01) as r:
        r.agent.hear("press tab")
        await r.finish()
        t = r.agent.trace
        heard = t.of("intent")[0]["t"]
        assert t.of("request")[0]["t"] - heard < 0.11
        assert t.of("start")[0]["t"] - heard >= 0.119


# safety and parsing ----------------------------------------------------------
@pytest.mark.parametrize("action,label,app", [
    ({"a": "click"}, "Delete Account", "Safari"), ({"a": "click"}, "Pay now", "Safari"),
    ({"a": "type", "text": "rm -rf"}, "", "Terminal"), ({"a": "key", "keys": "cmd+q"}, "", "Safari"),
    ({"a": "open_url", "url": "file:///etc"}, "", "Safari"), ({"a": "open_app", "app": "Terminal"}, "", "Finder")])
def test_refused(action, label, app):
    assert safety.check(action, label, app)


async def test_risky_click_ends_the_task():
    desk = FakeDesktop(items={"Delete all": (0, 0)})
    async with Rig(desk, lambda *_: ['{"a":"click","id":1}', DONE]) as r:
        r.agent.hear("clean up")
        await r.finish()
        assert r.agent.calls == 1
    assert desk.done == []


async def test_actions_split_across_chunks_and_junk():
    async def chunks():
        for c in ['```json\n{"a":"ke', 'y","keys":"tab"}\n', 'hello\n{"bad\n', '{"a":"done"}']:
            yield c
    assert [a["a"] async for a in parse_actions(chunks())] == ["key", "done"]


async def test_normal_speech_with_default_timing_costs_one_call():
    desk = FakeDesktop()
    async with Rig(desk, lambda *_: ['{"a":"open_app","app":"Calculator"}', DONE], **DEFAULTS) as r:
        await replay(r.agent.hear, "open notes no wait open the calculator".split())
        await r.finish()
        assert r.agent.calls == 1
    assert desk.done == [("open_app", "Calculator")]


# found by the first voice session ---------------------------------------------
async def test_half_sentences_do_not_cost_requests():
    async with Rig(FakeDesktop(), lambda *_: [DONE], **DEFAULTS) as r:
        await replay(r.agent.hear, ["open", 0.3, "notes", "and", "write", "about", "the", 0.3, "sea"], wps=4)
        await r.finish()
        assert r.agent.calls == 1


async def test_late_accessibility_tree_is_read_again_without_a_pixel_change():
    desk = FakeDesktop(items={"Toolbar": (0, 0)})

    def script(prompt, n):
        if n == 1:
            desk.items["First result"] = (50, 50)      # appears, but desk.dirty is not set
        return ['{"a":"click","id":2}', DONE] if "First result" in prompt else ['{"a":"look"}']
    async with Rig(desk, script, settle_max_ms=600) as r:
        r.agent.hear("click the first result")
        await r.finish()
    assert desk.done == [("click", (55, 55))]


async def test_gives_up_instead_of_looking_forever():
    async with Rig(FakeDesktop(), lambda *_: ['{"a":"look"}']) as r:
        r.agent.hear("click the unicorn")
        await r.finish()
        assert r.agent.calls == 3 and r.agent.trace.of("gave_up")


async def test_click_without_done_is_not_repeated():
    desk = FakeDesktop(items={"First result": (0, 0)})
    async with Rig(desk, lambda *_: ['{"a":"click","id":1}']) as r:
        r.agent.hear("click the first result")
        await r.finish()
    assert desk.done == [("click", (5, 5))]
