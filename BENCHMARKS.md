# Benchmarks

**quickhands took its first action 665 ms after the last word (median of 9 runs). A sequential agent with the same model took 1,100 ms.** Every quickhands run was under one second (609 to 711 ms). It finished the two-action search task in 1.5 s against 3.1 s.

![What each loop does during one instruction](docs/timeline.svg)

## Results

45 runs: 3 tasks, 5 setups, 3 rounds. 24 December 2026, M2 MacBook Air, 8 GB, macOS 27, Qwen 3.8 27B on Groq's free tier.

### All tasks

| Setup | Runs | Correct | First action, median | Fastest to slowest | All actions, median | Model calls | Input tokens |
|---|---|---|---|---|---|---|---|
| sequential | 9 | 8/9 | 1100 ms | 985 to 1133 ms | 1742 ms | 1.3 | 747 |
| sequential+plan | 9 | 9/9 | 1084 ms | 1003 to 1167 ms | 1699 ms | 1.0 | 538 |
| no-streaming | 9 | 9/9 | 690 ms | 620 to 785 ms | 1337 ms | 1.0 | 538 |
| no-speculation | 9 | 9/9 | 898 ms | 832 to 993 ms | 1536 ms | 1.0 | 538 |
| quickhands | 9 | 9/9 | 665 ms | 609 to 711 ms | 1365 ms | 1.0 | 538 |

### open: "open the calculator"

| Setup | Runs | Correct | First action, median | Fastest to slowest | All actions, median | Model calls | Input tokens |
|---|---|---|---|---|---|---|---|
| sequential | 3 | 3/3 | 1124 ms | 985 to 1130 ms | 1677 ms | 1.0 | 535 |
| sequential+plan | 3 | 3/3 | 1005 ms | 1003 to 1009 ms | 1607 ms | 1.0 | 535 |
| no-streaming | 3 | 3/3 | 660 ms | 620 to 691 ms | 1319 ms | 1.0 | 535 |
| no-speculation | 3 | 3/3 | 862 ms | 835 to 898 ms | 1478 ms | 1.0 | 535 |
| quickhands | 3 | 3/3 | 665 ms | 646 to 711 ms | 1309 ms | 1.0 | 535 |

### search: "open safari and search for scogo ai"

| Setup | Runs | Correct | First action, median | Fastest to slowest | All actions, median | Model calls | Input tokens |
|---|---|---|---|---|---|---|---|
| sequential | 3 | 2/3 | 1100 ms | 1080 to 1133 ms | 3086 ms | 2.0 | 1168 |
| sequential+plan | 3 | 3/3 | 1109 ms | 1099 to 1167 ms | 2413 ms | 1.0 | 540 |
| no-streaming | 3 | 3/3 | 726 ms | 690 to 732 ms | 1529 ms | 1.0 | 540 |
| no-speculation | 3 | 3/3 | 905 ms | 888 to 956 ms | 1763 ms | 1.0 | 540 |
| quickhands | 3 | 3/3 | 646 ms | 609 to 665 ms | 1477 ms | 1.0 | 540 |

### correction: "open notes no wait open the calculator"

| Setup | Runs | Correct | First action, median | Fastest to slowest | All actions, median | Model calls | Input tokens |
|---|---|---|---|---|---|---|---|
| sequential | 3 | 3/3 | 1035 ms | 1035 to 1102 ms | 1698 ms | 1.0 | 539 |
| sequential+plan | 3 | 3/3 | 1084 ms | 1033 to 1104 ms | 1699 ms | 1.0 | 539 |
| no-streaming | 3 | 3/3 | 659 ms | 639 to 785 ms | 1338 ms | 1.0 | 539 |
| no-speculation | 3 | 3/3 | 902 ms | 832 to 993 ms | 1536 ms | 1.0 | 539 |
| quickhands | 3 | 3/3 | 703 ms | 679 to 707 ms | 1404 ms | 1.0 | 539 |

## What the setups are

| Setup | Meaning |
|---|---|
| sequential | The traditional loop: wait for the instruction to end, screenshot, ask the model, do **one** action, repeat |
| sequential+plan | The same, but runs every action the model gave before looking again. A stronger baseline |
| no-streaming | quickhands, but waits for the full model reply before acting |
| no-speculation | quickhands, but does not ask the model until the 600 ms end-of-speech pause is over |
| quickhands | Everything on |

All five use the same model, prompt, element list and safety rules, and treat 600 ms of silence as the end of an instruction. quickhands may open an app after 500 ms.

## What made the difference

- **Thinking during the pause helped most.** Without it, the median first action goes from 665 to 898 ms.
- **Watching all the time also helped.** Even without speculation, quickhands beat sequential+plan (898 against 1,084 ms), because it does not have to stop and capture the screen first.
- **Streaming made little difference here.** Removing it cost 25 ms, which is within the noise of 9 runs. These replies are short and the model is fast. It should matter more with longer plans or a slower model, but we did not measure that.

## How it was measured

- **Clock:** starts when the last word is delivered, stops when the first action starts.
- **Speech is simulated.** Words are fed in at 2.8 words a second so that every setup hears exactly the same thing. Microphone and speech recognition delay is therefore not included.
- **With a real voice:** across 13 spoken commands in two sessions, the first action came 0.74 s (median) after the last *recognised* word, ranging from 0.66 to 1.35 s. Eleven of the 13 were under one second. This is a small sample, and recognition delay is again not included.
- **Order:** setups take turns within each round, so a slow network period affects all of them.
- **Correct** means the right app is in front at the end, no wrong app was opened, and for the search task, that a search for Scogo was made. It does not check that the results page finished loading.
- **The one failure** was the sequential agent on the search task. After opening Safari it asked the model again, and the model wrongly answered that it was done.
- Waiting for the free tier's rate limit happens between runs and is not counted.

## Limits of these numbers

- Three runs per task and setup is few. The gap between quickhands and the baselines is clear because their ranges do not overlap, but differences of about 50 ms mean nothing here.
- The baseline sleeps 0.5 s after each action to let the screen settle. This is a common design, but a shorter sleep would narrow the gap in "all actions". It does not affect "first action".
- The tasks are short and use only a few apps.
- The correction task tests a change made *while speaking*. Both kinds of agent got it right, because the sequential one waits for the whole sentence. A change made *after* the agent has started is covered by the offline tests and not timed here.

## Cost of staying aware

Watching the screen uses no model calls. In these runs, quickhands made one call per instruction and never needed a screenshot.

## Reproduce

```sh
python -m quickhands.benchmark --runs 3     # takes over the screen for about 8 minutes on the free tier
python -m quickhands.timeline runs/bench-qwen3.8-27b.jsonl docs/timeline.svg
```

The raw event log for every run is in [benchmarks/qwen3.8-27b.jsonl](benchmarks/qwen3.8-27b.jsonl).
