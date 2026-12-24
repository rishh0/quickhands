# quickhands

Talk to your Mac and it usually acts in under a second, without a faster model.

A traditional computer-use agent runs one step at a time: screenshot, think, act, repeat. While it thinks, it cannot see or hear. quickhands runs four loops at once (**observe, listen, infer, execute**), so none of them waits for another. The model is unchanged; the waiting around it is what goes away.

![What each loop does during one instruction](docs/timeline.svg)

Results and method: [BENCHMARKS.md](BENCHMARKS.md). Design: [ARCHITECTURE.md](ARCHITECTURE.md).

## The four problems

| Problem | What quickhands does | Test that reproduces it |
|---|---|---|
| The screen updates faster than the model answers | One-frame slot: new frames overwrite old ones, so there is never a backlog | `test_slow_model_gets_newest_frame_and_no_backlog` |
| The UI changes while a click is being generated | Looks the target up again just before clicking: follows it if it moved, refuses if it changed | `test_moved_button_is_clicked_at_its_new_place`, `test_vanished_button_is_not_clicked_and_model_looks_again` |
| The user changes the instruction mid-sentence | Every wording is a version. Old requests are cancelled and old actions refused, even halfway through typing | `test_change_mid_sentence_never_runs_the_old_plan`, `test_stop_interrupts_typing_mid_word` |
| Staying aware without burning credits | Watching is local and free. The model is called only for an instruction, and gets a screenshot only when the list of on-screen elements is not enough | `test_idle_agent_watches_but_makes_no_calls` |

## Setup

Needs an Apple Silicon Mac, Python 3.12+, Xcode Command Line Tools and a free [Groq API key](https://console.groq.com/keys). Developed on an M2 MacBook Air with macOS 27.

```sh
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env        # then add your GROQ_API_KEY
./ears/build.sh             # builds the small speech helper
```

In **System Settings > Privacy & Security**, allow your terminal under **Screen Recording** and **Accessibility**, then restart it. On the first run, allow **Microphone** and **Speech Recognition** for QuickEars.

## Run

```sh
python -m quickhands          # speak
python -m quickhands --text   # type instead
```

Try "Open Safari and search for Scogo AI", "Click the first result", or "Open Notes, no wait, open the calculator". Say **"stop"** to cancel at any moment, or press Ctrl-C to quit.

```sh
pytest                                        # offline, no API key needed
python -m quickhands.benchmark --fake --runs 1  # dry run, no API key, screen untouched
python -m quickhands.benchmark --runs 3         # real: takes over the screen for several minutes
```

## Privacy and safety

- Speech is recognised on the Mac. Audio never leaves it.
- The instruction, the front app's name and its visible element labels go to Groq. A screenshot goes only when that list is too short or a plan has failed.
- Each session is logged to `runs/`, including everything it heard. That folder is ignored by git.
- Fixed rules the model cannot override: no clicking buttons labelled delete, send, pay, submit and similar; no typing into terminals; only listed keyboard shortcuts; a cap on model calls per session.
- These rules read labels, so an unlabelled dangerous button would get through. Do not leave it running unattended.

## Limits

- macOS only, main display only, English (India) speech recognition.
- The free Groq tier allows 10 requests a minute. When that runs out, the agent waits and prints `rate_limited`.
- Tested on short tasks in Safari, Notes, Calculator and Finder, not on long multi-app work.
