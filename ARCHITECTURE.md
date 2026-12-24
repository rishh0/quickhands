# Architecture

## Idea

The model takes a few hundred milliseconds and we cannot change that. What we can change is everything that waits for it. A sequential agent adds up its delays: end-of-speech pause + screenshot + model + action + settling time. quickhands overlaps them.

```mermaid
flowchart LR
    mic([Microphone]) --> L[LISTEN<br/>partial transcripts]
    scr([Screen]) --> O[OBSERVE<br/>capture + change check]
    L -->|versioned intent| I[INFER<br/>stream actions]
    O -->|newest frame only| I
    I -->|action + version + target| E[EXECUTE<br/>re-check, then act]
    L -.->|new wording cancels| I
    L -.->|new wording refuses| E
    E -->|target changed: plan again| I
    E --> scr
```

All four are `asyncio` tasks in one process. Slow macOS calls run in threads, so the event loop stays free. Loops share only the objects in `state.py`.

## The loops

**Observe** (`mac.py`, `Agent.observe_loop`). Captures the display, scales it down and compares it with the previous frame in small tiles. The largest tile difference decides "changed", so a small popup counts as much as a full page load. The menu bar is ignored, otherwise the clock would count. The newest frame goes in `LatestSlot`, which holds exactly one. The target is 30 frames a second; on an M2 Air a capture alone takes about 38 ms, and the full agent managed about 16 frames a second during the benchmark.

**Listen** (`ears/`, `listen.py`, `Agent.hear`). A small Swift app runs Apple's on-device recogniser and streams partial text over a local socket. It is a separate app because macOS grants speech permission only to a bundle that declares a reason, and Terminal does not. Each change in wording creates a new `Intent` version and cancels any request in flight.

**Infer** (`brain.py`, `Agent.infer_loop`). Sends the instruction and visible elements, and reads back a stream of JSON actions. Each action is queued as soon as its closing brace arrives, so the first can run while the second is still being written.

**Execute** (`Agent.execute`). Before acting, each action must pass these checks in order:

1. Has an earlier action in the same plan failed? Then skip it.
2. Has the wording stayed still long enough for this kind of action?
3. Do the safety rules allow it?
4. Is the target still there, with the same role and label? If it moved, use its new position.
5. Is the instruction still the same version?

## Thinking early, acting late

The agent has to decide when the user has finished speaking. Waiting is safe but slow. quickhands separates *thinking*, which can be thrown away, from *acting*, which cannot.

| Silence since the last word | What is allowed |
|---|---|
| 400 ms | Ask the model |
| 500 ms | Open an app |
| 600 ms | Click, type, press keys, open links |

So part of the model's time is hidden inside a pause that had to happen anyway. If the last word cannot end a sentence ("open", "search for"), it waits 1 second before asking, so half-sentences do not cost requests.

## Seeing through names first, pixels second

macOS exposes a tree of on-screen elements with their roles, labels and positions. quickhands sends that list as text and lets the model answer with an element id.

- **Cheaper:** in our runs, a request was about 500-900 input tokens as text and about 2,200 with a screenshot.
- **Safer:** a named element can be checked again before clicking. A pixel coordinate cannot say what it was meant to be.

A screenshot is attached when fewer than 6 elements are visible or the last attempt failed. The model can then click by coordinates, and those pixels are compared with the frame it saw before the click goes through.

## Choices and trade-offs

| Choice | Instead of | Why | Cost |
|---|---|---|---|
| Local screen capture | WebRTC | The agent runs on the machine it controls, so there is no network hop to optimise | Remote control would need a transport layer |
| Qwen 3.8 27B on Groq | Gemini 3.5 Flash-Lite | In our probe the first action took 0.2-0.4 s against 1.1-7.2 s on Gemini's free tier | Smaller model, tight free limits |
| Fixed silence thresholds | A learned end-of-speech model | Simple and predictable | Slow speakers can be cut off mid-thought, though a later correction still wins |
| Cancel and re-ask on new wording | Editing the running request | Easy to reason about | Cancelled requests still use quota |
| Refusal by label | Asking for confirmation | Works without a dialog | Blocks some harmless buttons |

Prompt caching and WebRTC were suggested as possible tools. Neither is used: the fixed part of the prompt is only a few hundred tokens, and nothing here streams over a network except the model call.

## Files

| File | Role |
|---|---|
| `agent.py` | The four loops |
| `state.py` | Frame slot, intent versions, planned actions |
| `brain.py` | Prompt and model clients (Groq, Gemini, scripted fake) |
| `mac.py` | Capture, accessibility tree, mouse, keyboard |
| `safety.py` | Fixed rules |
| `listen.py`, `ears/` | Microphone, typed and replayed input |
| `baseline.py` | The sequential agent we compare against |
| `benchmark.py`, `timeline.py` | Measurements and the chart |
| `trace.py` | Event log that every number comes from |
| `fake.py` | Simulated desktop for fault-injection tests |
