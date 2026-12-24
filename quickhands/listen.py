"""Ways to hear the user: live microphone, typed lines, or a replayed transcript."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

from .state import now

APP = Path(__file__).parent.parent / "ears" / "QuickEars.app"


async def microphone(agent):
    """Receive partial transcripts from QuickEars.app until it disconnects."""
    if not APP.exists():
        raise SystemExit("Speech helper missing. Run: ./ears/build.sh")
    ended = asyncio.Event()

    async def client(reader, writer):
        try:
            async for line in reader:
                m = json.loads(line)
                if "text" in m:
                    agent.hear(m["text"])
                elif "ready" in m:
                    print("Listening. Say 'stop' to cancel, Ctrl-C to quit.", flush=True)
                elif "error" in m:
                    print("Speech error:", m["error"], flush=True)
                    ended.set()
        finally:
            writer.close()
            ended.set()

    server = await asyncio.start_server(client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    subprocess.run(["open", "-g", "-n", str(APP), "--args", str(port)], check=True)
    async with server:
        await ended.wait()


async def typed(agent):
    print("Type an instruction and press Enter (Ctrl-D to quit).", flush=True)
    while line := await asyncio.to_thread(sys.stdin.readline):
        agent.hear(line)


async def replay(hear, words, wps=2.8):
    """Deliver words at speaking pace. `words` may hold floats, meaning a pause in seconds.
    Returns when the last word was heard."""
    said = []
    for w in words:
        if isinstance(w, float):
            await asyncio.sleep(w)
            continue
        said.append(w)
        hear(" ".join(said))
        last = now()
        await asyncio.sleep(1 / wps)
    return last
