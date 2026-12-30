# Stage 1 report: safe bot

> These numbers are for the code as it was at the end of Stage 1. Stage 2 redesigned the clock and certified everything again; see `STAGE2.md`.

**Result:** `submit/bot.py` can be uploaded for Sneak Peek Hold'em today. It never broke a rule in 1,000 full matches. It is safe, not strong: it only checks and calls.

Measured on the 4-core development container, four matches at a time, in the organisers' unmodified engine with the clock set to 20 s. Raw output is in `results/stage1/`.

## Full 1,000-hand matches against the random bot

| Bot | Engine | Matches (all different) | Matches with any failure | True failure rate, 95% | Slowest reply | Longest match | Average match |
|---|---|---|---|---|---|---|---|
| **`submit/bot.py`** | prelims | 1,000 | **0** | 0 to 0.38% | 8 ms | 0.72 s | 0.36 s |
| Same strategy | finals | 300 | **0** | 0 to 1.3% | 8 ms | 0.83 s | 0.43 s |
| Sabotaged strategy | prelims | 100 | **0** | 0 to 3.7% | 509 ms | 5.9 s | 3.2 s |
| Sabotaged strategy | finals | 100 | **0** | 0 to 3.7% | 309 ms | 6.1 s | 3.9 s |

"Failure" means an invalid action, timeout, crash, lost connection, engine warning, or a reply slower than 2 s.

The sabotaged strategy crashes, hangs and returns nonsense on purpose. Across its 200 matches the wrapper absorbed 118,395 crashes and 3,932 hangs.

**Playing strength:** `submit/bot.py` won 520 of 1,000 matches against the random bot, 52.0% (95% interval 48.9% to 55.1%). That can't be told apart from a coin flip.

## Design choices you may be asked to defend

| Choice | Reason |
|---|---|
| A repair never commits more chips than the strategy asked for, apart from rounding a small bet up by at most one big blind | Plain clamping would turn "raise to 3,500" into a 5,000 all-in when the minimum raise is 5,000. We call instead |
| Fold becomes check when checking is free | Folding for free can only lose |
| Time per decision comes from time left per hand left | It speeds up by itself on a slow machine |
| Three cost levels: full, reduced, minimal | At 60% and 25% of an even spend, thinking gets cheaper |
| Hard stop at 0.5 s or less per callback | One engine message can trigger two callbacks (hand start, then decision), so the worst case is about 1 s, half the 2 s limit |
| After 3 hangs in a row the strategy rests for 25 hands, then 50, and so on | Losing some hands beats losing the match |
| The bot reads only the public state fields | Anything else would be an exploit; a test makes sure of it |

## What testing caught

1. **My first certification was worthless.** The test bots used a fixed random seed and ignored their cards, so 100 matches were two matches repeated 50 times. Bots now vary with the deal, and the certifier counts only matches that really differ.
2. **Three safety features weren't properly tested.** I broke ten features on purpose and the tests missed three. All ten are now caught.

## Limits of this result

- The hard timer works on Linux and macOS, not on plain Windows. There, only the strategy's own deadline checks protect against a hang.
- It can't interrupt one long call into numpy or eval7. Stage 2 must make such calls in small batches.
- The only opponent so far is the random bot.
- Times are from this container. Run `python -m tools.calibrate` on your machine to compare.
- To run in the finals engine I had to write down how many cards each pass needs (`tests/finals_variant.py`). It has no strategy, but the Stage 5 Anaconda rehearsal should not reuse it.
