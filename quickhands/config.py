from dataclasses import dataclass


@dataclass
class Config:
    model: str = "qwen/qwen3.8-27b"   # served by Groq; "gemini-..." also works
    # observe
    fps: int = 30
    change_threshold: float = 1.5     # mean grey-level difference in the most-changed tile
    image_width: int = 768
    # listen -> infer: how long the transcript must sit still
    speculate_ms: int = 400           # start thinking; longer than a normal gap between words
    unfinished_ms: int = 1000         # patience when the words so far cannot be a whole instruction
    commit_safe_ms: int = 500         # allow harmless actions (open an app)
    commit_ms: int = 600              # allow clicks, typing, keys
    # infer
    max_steps: int = 8                # model calls per instruction
    max_calls: int = 60               # hard cap per run
    requests_per_min: int = 10        # free-tier limit on Groq for this model
    tokens_per_min: int = 7000        # free-tier input limit; the benchmark paces itself
    few_elements: int = 6             # attach a screenshot when accessibility shows fewer than this
    request_timeout: float = 8.0
    settle_quiet_ms: int = 150        # the screen is "settled" after this much stillness
    settle_max_ms: int = 1500
    # ablation switches used by the benchmark
    streaming: bool = True            # run action 1 while action 2 is still being generated
    speculative: bool = True          # think before the user has clearly finished
