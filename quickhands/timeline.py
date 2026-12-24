"""Draw what each loop was doing during two real benchmark runs, from their traces.

    python -m quickhands.timeline runs/bench-....jsonl docs/timeline.svg"""
import json
import statistics as st
import sys
from html import escape
from pathlib import Path

from .benchmark import TASKS
from .config import Config

LANES = {"Listen": "#257de0", "Observe": "#f47230", "Infer": "#00b894", "Execute": "#f2a600"}
INK, SOFT, GRID, BG = "#191919", "#666666", "#e6e6e6", "#ffffff"
W, LEFT, RIGHT, LANE, BAR = 1000, 100, 24, 34, 18
FONT = 'font-family="-apple-system, Segoe UI, Helvetica, Arial, sans-serif"'


def typical(rows, setup, task):
    """The successful run whose first action is closest to the median, so nothing is cherry-picked."""
    rows = [r for r in rows if r["setup"] == setup and r["task"] == task and r["ok"]]
    if not rows:
        raise SystemExit(f"no successful {setup}/{task} run")
    middle = st.median(r["first_ms"] for r in rows)
    return min(rows, key=lambda r: abs(r["first_ms"] - middle))


def segments(row):
    """(lane, start, end, label), in seconds after the last word."""
    ev = row["trace"]
    zero = next(e["t"] for e in ev if e["event"] == "start") - row["first_ms"] / 1000
    at = lambda e: e["t"] - zero
    first_word = -(len(TASKS[row["task"]][0]) - 1) / 2.8
    out = [("Listen", first_word, 0.0, "speech")]
    pick = lambda name: [e for e in ev if e["event"] == name]
    requests, ends = pick("request"), pick("response_end")
    for q in requests:
        after = [e for e in ends + pick("cancelled") if e["t"] >= q["t"]]
        if after:
            out.append(("Infer", at(q), at(min(after, key=lambda e: e["t"])), "model"))
    acted = pick("acted")
    for s in pick("start"):
        end = next((e for e in acted if e["t"] >= s["t"]), None)
        if end:
            out.append(("Execute", at(s), at(end), s["action"]["a"].replace("_", " ")))
    last = max(s[2] for s in out)
    if row["setup"].startswith("sequential"):
        free = Config.commit_ms / 1000          # it looks only when it is about to ask the model
        for q in requests:
            before = [at(e) + 0.5 for e in acted if e["t"] < q["t"]]
            out.append(("Observe", max([free, *before]), at(q), ""))
    else:
        out += [("Observe", first_word, last, "every frame; only the newest is kept"), ("Listen", 0.0, last, "")]
    return out


def draw(rows, task="search"):
    runs = [(title, typical(rows, setup, task)) for title, setup in
            (("Traditional sequential agent", "sequential"), ("quickhands: four loops at once", "quickhands"))]
    data = [(title, row, segments(row)) for title, row in runs]
    lo = min(s[1] for _, _, seg in data for s in seg) - 0.1
    hi = max(s[2] for _, _, seg in data for s in seg) + 0.25
    x = lambda t: LEFT + (t - lo) / (hi - lo) * (W - LEFT - RIGHT)
    panel = 4 * LANE + 74
    height = 66 + 2 * panel + 34
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" {FONT}>',
         f'<title>Loop activity for "{escape(" ".join(TASKS[task][0]))}"</title>',
         f'<rect width="{W}" height="{height}" fill="{BG}"/>',
         f'<text x="16" y="28" font-size="18" font-weight="600" fill="{INK}">'
         f'"{escape(" ".join(TASKS[task][0]))}"</text>',
         f'<text x="16" y="48" font-size="13" fill="{SOFT}">One typical real run of each agent. '
         f'Same model, same Mac. Seconds after the last word.</text>']
    for i, (title, row, seg) in enumerate(data):
        top = 66 + i * panel
        base = top + 40
        s.append(f'<text x="16" y="{top + 20}" font-size="14" font-weight="600" fill="{INK}">{title}</text>')
        for t in range(int(lo) - 1, int(hi) + 1):
            if lo <= t <= hi:
                s.append(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{base}" y2="{base + 4 * LANE}" stroke="{GRID}"/>')
                if i == 1:
                    s.append(f'<text x="{x(t):.1f}" y="{base + 4 * LANE + 18}" font-size="12" text-anchor="middle" '
                             f'fill="{SOFT}">{t} s</text>')
        for n, (lane, colour) in enumerate(LANES.items()):
            y = base + n * LANE + (LANE - BAR) / 2
            s.append(f'<text x="16" y="{y + 13}" font-size="13" fill="{INK}">{lane}</text>')
            for name, a, b, label in seg:
                if name != lane:
                    continue
                width = max(2.0, x(b) - x(a) - 2)
                faint = ' fill-opacity="0.3"' if name == "Listen" and a >= 0 else ""
                s.append(f'<rect x="{x(a):.1f}" y="{y}" width="{width:.1f}" height="{BAR}" rx="4" fill="{colour}"{faint}>'
                         f'<title>{lane}: {label} {a:.2f} to {b:.2f} s</title></rect>')
                if label and width > 7.2 * len(label) + 12:
                    s.append(f'<text x="{x(a) + 7:.1f}" y="{y + 13}" font-size="12" fill="{INK}">{label}</text>')
        fx = x(row["first_ms"] / 1000)
        s.append(f'<line x1="{fx:.1f}" x2="{fx:.1f}" y1="{base - 8}" y2="{base + 4 * LANE}" stroke="{INK}" '
                 f'stroke-width="1.5" stroke-dasharray="4 3"/>')
        s.append(f'<text x="{fx + 6:.1f}" y="{base - 2}" font-size="13" font-weight="600" fill="{INK}">'
                 f'first action {row["first_ms"]} ms</text>')
    return "\n".join([*s, "</svg>"])


if __name__ == "__main__":
    source, target = sys.argv[1:3]
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    Path(target).write_text(draw([json.loads(x) for x in open(source)]))
    print("wrote", target)
