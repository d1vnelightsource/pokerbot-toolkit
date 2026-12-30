# Stage 4 report: strategy

**Result:** the new strategy **is now `submit/bot.py`** (v04). It won 99 of 100 matches against the previous version and all 300 against the six held-out opponents. It beats all 13 bots of the open pool. Against Slumbot, a strong public Hold'em bot, it is close to even, probably slightly behind.

`STRATEGY.md` explains how the bot decides and why, written for judges. Raw output is in `results/stage4/`; the record of every gate attempt is `arena/ledger.jsonl`.

## One question is now worth more than any code

**Does ISTC rank by matches won or by chips?** I built the lead lock you asked for: once our lead covers every blind we could still lose, we fold home. Against the same bot without it, the one with the lock **won 84% of 80 matches (74% to 90%)** in the arena and 44 of 60 (61% to 83%) in the real engine, with 0 failures. It costs 7 chips per hand, so it is wrong if chips decide. If a rival has a lock too, the advantage over them is gone.

It is **off** until you tell me. The switch is `ranking_by_wins` in `toolkit/config.py`.

## The gate, twice

| Opponent | Matches | v03: won, chips per hand | v04: won, chips per hand (95% interval) |
|---|---|---|---|
| The submission before it | 100 | 95%, +22 | **99%**, +89 (+81 to +96) |
| Strangers (held out) | 50 | 100%, +66 | 100%, +183 (+124 to +243) |
| Trapper (held out) | 50 | 100%, +83 | 100%, +102 (+93 to +112) |
| Over-bettor (held out) | 50 | 100%, +143 | 100%, +229 (+215 to +243) |
| Switcher (held out) | 50 | 100%, +141 | 100%, +176 (+147 to +205) |
| Small-ball (held out) | 50 | 98%, +64 | 100%, +155 (+145 to +164) |
| Exploiter (held out) | 50 | 100%, +144 | 100%, +242 (+226 to +258) |

Winning 50 of 50 means a true win rate of at least 87% (95% confidence). "Strangers" is new: a different random personality in every match.

## The submission against the pool

| Opponent | Matches | Won (95% interval) | Chips per hand (95% interval) |
|---|---|---|---|
| Tight | 50 | 94% (81% to 100%) | +26 (+21 to +31) |
| Pot-odds bot (our v02) | 50 | 100% (89% to 100%) | +72 (+65 to +79) |
| Our v03 | 50 | 100% (89% to 100%) | +89 (+79 to +98) |
| Deceiver | 50 | 100% (89% to 100%) | +119 (+113 to +126) |
| Bluff-heavy | 50 | 100% (89% to 100%) | +133 (+120 to +147) |
| Random rivals | 50 | 100% (89% to 100%) | +136 (+94 to +179) |
| Adaptive | 50 | 100% (89% to 100%) | +254 (+241 to +267) |
| Random | 50 | 100% (89% to 100%) | +307 (+294 to +321) |
| Maniac | 50 | 100% (89% to 100%) | +619 (+592 to +645) |
| Caller (also our v01) | 50 | 100% (89% to 100%) | +930 (+912 to +948) |
| Organisers' sample bot | 50 | 100% (89% to 100%) | +2,457 (+2,455 to +2,459) |

Significantly above 50% against every one. **Worst matchup: the tight bot, 94%.** No fallbacks or problems, slowest reply 52 ms. These deals were not used for tuning.

- "Random rivals" have a different random personality in every match.
- The deceiver folds to everything until we have learned to bluff it, then stops folding. It is there to test that learning can't be turned against us.

## What each part contributes

Each part switched off in turn, 24 matches against each of five opponents, on deals not used for tuning. To save time, these runs used minimal effort.

| Switched off | Matches won | Chips per hand lost, on average | Where it matters most |
|---|---|---|---|
| Nothing | 97% | | |
| Reading their likely hands from their actions | 33% | 97 | Everywhere |
| Our bidding in the auction | 85% | 46 | Everywhere |
| Learning about the opponent | 75% | 40 | Against our own v03: 25% won instead of 100% |
| The "balanced expert" theory | 95% | 13 | Against a balanced bot: 63 |
| Looking one step ahead when checking | 98% | 12 | Against the pot-odds bot: 39 |
| The solver's value of later betting | 97% | 11 | Against v03: 27 |
| Sharper picture as evidence grows | 98% | 5 | Against the random rivals: 15 |

## An outside opponent

Slumbot plays ordinary Hold'em with other blinds and no auction, so this checks only our betting. Results are in big blinds per hand with the luck of the deal removed. **Always folding would lose 0.75.**

| Version | Hands | Result (95% interval) |
|---|---|---|
| v03 | 1,500 | -0.57 (-1.31 to +0.17) |
| A looser version, corrected because of this test | 2,000 | -1.55 (-2.69 to -0.42) |
| Almost v04 (two settings differ slightly) | 1,500 | +0.15 (-0.78 to +1.09) |
| **v04** | 3,500 | **-0.25 (-0.84 to +0.33)** |

So v04 is close to Slumbot, probably slightly behind, and the interval is still wide.

## In the organisers' real engine

1,000 hands each, 20 s clock, every match different. This is the exact file in `submit/bot.py`.

| Opponent | Matches | Failures | Won | Average match | Longest match | Slowest reply |
|---|---|---|---|---|---|---|
| Random rivals | 100 | 0 | 100 | 8.3 s | 11.2 s | 28 ms |
| Maniac | 100 | 0 | 100 | 10.4 s | 11.8 s | 37 ms |
| Random | 100 | 0 | 100 | 6.5 s | 8.7 s | 20 ms |
| Random rivals, **crowded machine** | 64 | 0 | 64 | 15.1 s | 17.0 s | 76 ms |

- 0 failures in 364 matches means a true failure rate below about 1% (95% confidence).
- "Crowded" means 16 matches at once on 4 cores, which makes everything several times slower. There the bot uses more than your 12 s target on purpose: it plays normally for as long as it can and finishes by 17 s.

## The solver

It gives the published values for two small test games: Kuhn poker (-0.0555) and Leduc poker (-0.0854). For our game it solves a simplified version in under two minutes. A perfect opponent would win 1.2 chips per hand against that solution, **inside the simplified game only**. The stored table is 72 KB.

As in the plan, it had to earn its place. A bot that plays the table directly lost 96% of its matches to our main strategy, so we use only what it says about the value of later betting and about how a balanced player acts.

## What testing caught

| Problem | How it showed | Effect of the fix |
|---|---|---|
| The solver's values were measured after the next card, but we used them before it | We folded 87% of hands to a raise from v03 | With the next two fixes: 44% of matches won against v03 became 94% |
| Limping ignored that the big blind may still raise | v03 raised 98% of our limps | See above |
| Every big bet was read as strength, even from someone who always bets big | We over-folded to v03's usual opening size | See above |
| Someone who raises often was believed to raise with weak hands | We lost whole stacks to Slumbot with hands like king-four | With the changes made alongside it, the Slumbot result went from -1.55 to about even |
| **Far too slow on a busy machine.** v04 as first accepted used 19.5 of its 20 seconds and checked or folded blindly for much of the match | 16 matches at once on 4 cores | Rewritten to be two to three times faster with identical moves, plus a low gear for very slow machines. Now 17.0 s, with every hand played |
| The faster version made one different move in the first hand of a match | The gate's "same moves" check refused it | Fixed; then identical over 200 matches |
| Tests rebuilt a bot while a comparison was running, which mixed two versions | One row of results made no sense | The arena now plays from fixed copies. The gate was never affected |

I also broke 71 parts of the new code on purpose. That exposed eight gaps in the tests, and all are closed. All 424 tests pass in a fresh copy of the project.

## Tried and dropped

- **A theory that a player's actions mean nothing.** It improved predictions against random bots, which we beat anyway, but lost 31 chips per hand against our own v04.
- **Playing safer when ahead**, on top of the lead lock: 45% of 100 matches, so no gain.
- **More or bigger bet sizes, and higher or lower bids:** worse, or no measurable difference.

## Limits

- **I wrote every opponent in the pool.** They now play much better than in Stage 3, but they share my ideas. Slumbot is the only independent check, and it covers only the betting.
- The bidding was tuned against our own opponents. Real rivals may bid very differently. It adapts to serial over-bidders, but little else.
- Against bots that act regardless of their cards, our reading of their hands is worse than ignoring their actions. We still win those matches easily.
- Until we have seen a player for some dozens of hands, we rely on what a typical player does, as I imagined one.
