# Stage 3 report: test arena

**Result:** we have an arena whose verdicts can be trusted, and a gate that every change must pass. The pot-odds bot passed the first gate and **is now `submit/bot.py`**. It beat the old check-and-call bot 100 to 0 and all five held-out opponents.

Raw output is in `results/stage3/`; the record of the gate is `arena/ledger.jsonl`.

## Can the arena be trusted?

| Question | Check | Result |
|---|---|---|
| Does it match the organisers' engine? | 32 full matches of both games, compared line by line with the real engine | All 32 identical (596,964 log lines) |
| Does it repeat itself? | Same matches with 1 and with 4 workers | Identical |
| Does it invent differences? | 300 matches between two equally good bots | 49.0% won (45.3% to 52.8%), so no difference claimed |
| Does it notice real ones? | Four planted changes to our bot | All four clear within 5 to 15 pairs of matches |
| Do its 95% intervals hold? | Simulation of 75 situations | At least 95% in every one |
| Can a change that is no better slip through? | 20,000 simulated gate runs | 2.7% do |
| Does it miss small gains? | 2,000 simulated gate runs per size | A gain of about half to one chip per hand passes 97% of the time |

## How it works

- **The organisers' own code runs both sides.** Only the network connection between engine and bot is replaced. It needed no changes to go from the prelims game to the finals game, so ISTC's engine should work the day it is published.
- **Every set of deals is played twice, seats swapped.** Between near-identical bots this cancels 80% to 95% of the luck. The two matches count as one result.
- **All bots are played from the single file we would upload.**

## The gate

A change becomes our submission only if, on deals never used before, it

1. plays clean, on-time matches in the real engine,
2. beats the current submission,
3. beats every held-out opponent, and
4. wins no fewer matches against any of them than the current submission does.

"Beat" means winning chips per hand with 95% confidence and at least half the matches.

First run, the pot-odds bot:

| Opponent | Matches | Won (95% interval) | Chips per hand (95% interval) |
|---|---|---|---|
| Check-and-call bot (the old submission) | 100 | 100% (93% to 100%) | +50.7 (+50.0 to +51.3) |
| Over-bettor (held out) | 50 | 66% (50% to 79%) | +8.0 (+3.6 to +12.5) |
| Trapper (held out) | 50 | 74% (59% to 86%) | +6.3 (+3.4 to +9.2) |
| Small-ball (held out) | 50 | 80% (64% to 92%) | +9.5 (+7.0 to +11.9) |
| Switcher (held out) | 50 | 98% (84% to 100%) | +52.4 (+42.2 to +62.6) |
| Exploiter (held out) | 50 | 100% (87% to 100%) | +56.4 (+51.8 to +61.1) |

## The new submission against the pool

| Opponent | Matches | Won (95% interval) | Chips per hand (95% interval) |
|---|---|---|---|
| Tight | 50 | 70% (55% to 82%) | +5.8 (+3.1 to +8.5) |
| Adaptive | 50 | 96% (84% to 100%) | +21.3 (+18.1 to +24.5) |
| Bluff-heavy | 50 | 98% (86% to 100%) | +47.0 (+43.1 to +50.8) |
| Organisers' sample bot | 50 | 100% (89% to 100%) | +40.7 (+40.0 to +41.4) |
| Caller | 50 | 100% (89% to 100%) | +51.3 (+50.4 to +52.1) |
| Our first submission | 50 | 100% (89% to 100%) | +51.3 (+50.4 to +52.1) |
| Random | 50 | 100% (89% to 100%) | +143.1 (+134.4 to +151.7) |
| Maniac | 50 | 100% (89% to 100%) | +143.6 (+136.1 to +151.2) |

Significantly above 50% against all 8. **Worst matchup: the tight bot, 70%.** No fallbacks, errors or invalid actions. Average thinking time 5.9 s a match, slowest reply 33 ms.

In the organisers' real engine it played 400 more matches (200 each against the maniac and the adaptive bot) with **0 failures**. The slowest reply took 25 ms and the longest match 6.7 s.

## What this taught us about our bot

- **Thinking harder barely pays yet.** Full effort was no better than minimal effort (+0.1 chips per hand, -0.3 to +0.5). The gains to come are in strategy, not precision.
- **We bet for value too often.** One of my four planted "flaws", betting only with stronger hands, turned out to be an improvement: +1.2 chips per hand (+0.5 to +2.0). That is the first thing to try in Stage 4.

## What testing caught

| Problem | Fix |
|---|---|
| The usual textbook interval can be badly wrong near 0% and 100%: "95%" held as little as 15% of the time | A method that held at least 95% in every simulated case |
| The check against the real engine gave false alarms on a busy machine | Both clocks now stand still in repeatable matches |
| Results seen from the other bot's side listed the two matches in the wrong order | Fixed; no score was affected |

I also broke 21 parts of the arena and gate on purpose. That exposed four gaps in the tests, and all are closed.

## Design choices you may be asked to defend

| Choice | Reason |
|---|---|
| Chips per hand decides, not matches won | Swapping seats cancels far more luck in chips than in match results, so small gains show up much sooner. Winning at least half the matches is still required |
| Results are checked up to four times, with intervals 20% wider | Clear cases finish early. Without the wider intervals, a useless change would pass about twice as often |
| Held-out bots are locked away in code | Tuning against them, even by accident, would make the gate worthless |
| Every attempt is recorded before it is played | Nobody can quietly retry until something passes |

## Limits

- **I wrote all the opponents, and most are weak.** Beating them does not tell us how we would do against strong teams. Two held-out bots lost almost every match, so Stage 4 needs harder ones.
- The arena judges play, not speed. Speed and safety are checked in the real engine.
- The gate can't see gains much below half a chip per hand.
