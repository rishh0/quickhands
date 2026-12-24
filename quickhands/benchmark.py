"""Agent vs. sequential baseline, with the same model, on the same Mac.

Speech is replayed word by word at speaking pace so every setup hears identical input.
Latency = last word -> first action starts. Real microphone/recogniser delay is NOT included.
Results are appended to a JSONL file; rerun the command to continue after a rate limit."""
import argparse
import asyncio
import json
import statistics as st
import subprocess
from dataclasses import replace
from pathlib import Path

from .agent import Agent
from .baseline import Baseline
from .config import Config
from .listen import replay
from .state import now
from .trace import Trace

TASKS = {
    "open": ("open the calculator".split(), ["Calculator"]),
    "search": ("open safari and search for scogo ai".split(), ["Safari"]),
    "correction": ("open notes no wait open the calculator".split(), ["Calculator"]),
}
SETUPS = {
    "sequential": None,                                      # one action per screenshot
    "sequential+plan": None,                                 # whole plan per screenshot
    "no-streaming": dict(streaming=False),
    "no-speculation": dict(speculative=False),
    "quickhands": {},
}


async def one(setup, task, desktop, brain, cfg):
    words, apps = TASKS[task]
    trace = Trace()
    if setup.startswith("sequential"):
        base = Baseline(desktop, brain, cfg, trace, one_action=setup == "sequential")
        end = await replay(lambda _: None, words)
        ok = await asyncio.wait_for(base.run_instruction(" ".join(words), end), 90)
        calls = base.calls
    else:
        agent = Agent(desktop, brain, replace(cfg, **SETUPS[setup]), trace)
        loops = asyncio.create_task(agent.run())
        try:
            await asyncio.sleep(0.3)
            end = await replay(agent.hear, words)
            await asyncio.wait_for(agent.idle.wait(), 90)
        finally:
            loops.cancel()
            await asyncio.gather(loops, return_exceptions=True)
        ok, calls = bool(trace.of("done")), agent.calls
    if errors := trace.of("error"):
        raise RuntimeError(errors[0]["error"])
    starts, ends = trace.of("start"), trace.of("acted")
    zero = end - trace.t0
    wrong = [s["action"]["app"] for s in starts if s["action"]["a"] == "open_app" and s["action"]["app"] not in apps]
    usage = [e["usage"] for e in trace.of("response_end")]
    return dict(setup=setup, task=task, calls=calls, wrong=wrong,
                ok=ok and not wrong and desktop.front_app() in apps and (
                    task != "search" or any("scogo" in json.dumps(e["action"]).lower() for e in ends)),
                first_ms=round((starts[0]["t"] - zero) * 1000) if starts else None,
                total_ms=round((ends[-1]["t"] - zero) * 1000) if ends else None,
                tokens_in=sum(u.get("in", 0) for u in usage), tokens_out=sum(u.get("out", 0) for u in usage),
                trace=trace.events)


def table(rows):
    out = ["| Setup | Runs | Correct | First action, median | Fastest to slowest | All actions, median | Model calls | Input tokens |",
           "|---|---|---|---|---|---|---|---|"]
    for setup in SETUPS:
        r = [x for x in rows if x["setup"] == setup]
        first, total = [x["first_ms"] for x in r if x["first_ms"] is not None], [x["total_ms"] for x in r if x["ok"]]
        if first:
            out.append(f"| {setup} | {len(r)} | {sum(x['ok'] for x in r)}/{len(r)} | {st.median(first):.0f} ms | "
                       f"{min(first)} to {max(first)} ms | {f'{st.median(total):.0f} ms' if total else '-'} | "
                       f"{st.mean(x['calls'] for x in r):.1f} | {st.mean(x['tokens_in'] for x in r):.0f} |")
    return out


def report(rows):
    out = ["\n### All tasks\n", *table(rows)]
    for task, (words, _) in TASKS.items():
        out += [f"\n### {task}: \"{' '.join(words)}\"\n", *table([x for x in rows if x["task"] == task])]
    return "\n".join(out)


async def main(args):
    cfg = Config(model=args.model, max_calls=6)
    path = Path(args.out or f"runs/bench-{'fake' if args.fake else args.model.split('/')[-1]}.jsonl")
    path.parent.mkdir(exist_ok=True)
    rows = [json.loads(x) for x in path.open()] if path.exists() else []
    if args.fake:
        from .brain import FakeBrain
        from .fake import FakeDesktop

        def script(prompt, _):
            app = "Safari" if "safari" in prompt else "Calculator" if "calculator" in prompt else "Notes"
            return ['{"a":"open_app","app":"%s"}' % app, '{"a":"done"}']
        desktop, brain = FakeDesktop(), FakeBrain(script, 0.7, 0.1)
    else:
        from dotenv import load_dotenv

        from .brain import make_brain
        from .mac import MacDesktop
        load_dotenv()
        desktop, brain = MacDesktop(cfg), make_brain(cfg)
        await brain.warm()
    # Interleave setups so network drift affects all of them equally
    for rep in range(args.runs):
        for task in args.tasks:
            for setup in args.setups:
                if sum(r["task"] == task and r["setup"] == setup for r in rows) > rep:
                    continue
                if not args.fake:   # neutral start: a Finder window on this folder
                    subprocess.run(["open", "-a", "Finder", str(Path.cwd())], check=True)
                    await asyncio.sleep(1.2)
                await brain.room_for(3000)
                try:
                    row = await one(setup, task, desktop, brain, cfg)
                except Exception as err:
                    if not isinstance(err, TimeoutError):   # API trouble: note it, retry on the next command
                        print(f"{rep + 1} {task:<11}{setup:<16} not counted: {str(err)[:160]}", flush=True)
                        with path.with_suffix(".errors").open("a") as f:
                            f.write(f"{setup} {task} {str(err)[:300]}\n")
                        if "PerDay" in str(err) or "per day" in str(err):
                            print("Daily limit reached. Run the same command again after the reset.")
                            print(report(rows))
                            return
                        continue
                    row = dict(setup=setup, task=task, calls=0, wrong=[], ok=False, first_ms=None, total_ms=None,
                               tokens_in=0, tokens_out=0, trace=[], note="timeout")
                rows.append(row)
                with path.open("a") as f:
                    f.write(json.dumps(row, default=str) + "\n")
                print(f"{rep + 1} {task:<11}{setup:<16} first={row['first_ms']} total={row['total_ms']} "
                      f"calls={row['calls']} ok={row['ok']} wrong={row['wrong']}", flush=True)
    print(report(rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--model", default=Config.model)
    p.add_argument("--fake", action="store_true", help="dry run without the API or the real screen")
    p.add_argument("--tasks", nargs="+", default=list(TASKS), choices=TASKS)
    p.add_argument("--setups", nargs="+", default=list(SETUPS), choices=SETUPS)
    p.add_argument("--out")
    asyncio.run(main(p.parse_args()))
