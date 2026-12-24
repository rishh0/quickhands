import argparse
import asyncio
import os

from dotenv import load_dotenv

from . import listen
from .agent import Agent
from .brain import make_brain
from .config import Config
from .trace import Trace, run_path


async def start(args):
    from .mac import MacDesktop
    cfg = Config(model=args.model, max_calls=args.max_calls)
    trace = Trace(run_path("live"), echo=True)
    brain = make_brain(cfg)
    brain.on_limit = lambda s: trace("infer", "rate_limited", wait_s=round(s, 1))
    await brain.warm()
    agent = Agent(MacDesktop(cfg), brain, cfg, trace)
    await agent.run(listen.typed(agent) if args.text else listen.microphone(agent))


def main():
    p = argparse.ArgumentParser(prog="quickhands")
    p.add_argument("--text", action="store_true", help="type instructions instead of speaking")
    p.add_argument("--model", default=Config.model)
    p.add_argument("--max-calls", type=int, default=Config.max_calls, help="stop after this many model calls")
    args = p.parse_args()
    load_dotenv()
    needed = "GEMINI_API_KEY" if args.model.startswith("gemini") else "GROQ_API_KEY"
    if not os.getenv(needed):
        raise SystemExit(f"Put {needed} in .env first")
    try:
        asyncio.run(start(args))
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
