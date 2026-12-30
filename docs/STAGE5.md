# Stage 5 report: rehearsal

**Result:** last year's finals game went from nothing to a certified bot in **2 hours 57 minutes of the 4 allowed**. A safe bot was ready after 2 minutes and the main strategy was accepted after 42. The Sneak Peek bot is certified over 1,000 full matches with 0 failures.

**This was not a blind test.** I had read the Anaconda rules in Stage 0. I wrote no Anaconda code before the clock started and used none of the author's code.

## Please keep `organisers-files.zip`

The GitHub page with the organisers' engines is no longer public. It worked when I cloned it; on 29 December it was deleted, renamed or private, I can't tell which. Without the engines nothing can be tested, and this cloud machine is temporary. So I packed the 15 files the toolkit needs: both engines, the `pkbot` client, both problem statements and the bot guide. They have no licence, so please don't publish them. The author's own bots are not included.

## Your "done means" list

| You asked for | Status |
|---|---|
| 0 crashes, invalid actions and timeouts over 1,000 full matches | **Done.** 1,000 different matches of the exact file in `submit/bot.py`: 0 failures, 999 won. The true failure rate is below 0.4% per match (95% confidence) |
| Win rate significantly above 50% against every pool opponent | **Done for both games.** Sneak Peek: all 13 pool and 6 held-out opponents (`STAGE4.md`). Anaconda: all 12 and 6, see below |
| `PLAYBOOK.md`: adapting to a new variant, step by step | **Done**, written from the rehearsal log. I then followed it word for word for a third game, see below |
| Every strategy choice explained for the judges | **Done**: `STRATEGY.md`, now with Anaconda |

## The Anaconda bot

The upload is `submit/anaconda.py`. All results are from deals not used for tuning.

| Opponent | Matches | Won (95% interval) | Chips per hand (95% interval) |
|---|---|---|---|
| Solver bot (plays only the solved strategy) | 24 | 96% (73% to 100%) | +17 (+13 to +21) |
| Pot-odds bot | 24 | 100% (77% to 100%) | +60 (+52 to +69) |
| Tight | 24 | 100% (77% to 100%) | +91 (+81 to +100) |
| Deceiver | 24 | 100% (77% to 100%) | +99 (+90 to +108) |
| Random rivals | 24 | 100% (77% to 100%) | +111 (+76 to +146) |
| Bluff-heavy | 24 | 100% (77% to 100%) | +128 (+111 to +146) |
| Adaptive | 24 | 100% (77% to 100%) | +194 (+173 to +215) |
| Organisers' sample bot | 24 | 100% (77% to 100%) | +488 (+477 to +499) |
| Random | 24 | 100% (77% to 100%) | +536 (+517 to +555) |
| Maniac | 24 | 100% (77% to 100%) | +539 (+514 to +564) |
| Caller (also our first Anaconda upload) | 24 | 100% (77% to 100%) | +754 (+742 to +765) |

**Worst matchup: the solver bot.** Against the six held-out bots it won 72 of 72 matches, 12 against each, in the quick version of the gate.

In the organisers' real engine, 1,000 hands each:

| Opponent | Matches | Failures | Won | Average match | Longest match | Slowest reply |
|---|---|---|---|---|---|---|
| Random rivals | 100 | 0 | 97 | 8.3 s | 10.5 s | 28 ms |
| Maniac | 100 | 0 | 100 | 9.3 s | 10.9 s | 39 ms |
| Random rivals, crowded machine | 64 | 0 | 60 | 16.9 s | 17.1 s | 111 ms |

**An improved version was refused.** It beat this one by 89 chips a hand (77 to 100) but won only 70% against the held-out trapper, where this one wins 96%. So the gate kept the older version, as you asked.

## The Sneak Peek bot

The file was rebuilt with the final toolkit. It makes exactly the same moves as the Stage 4 version (200 matches compared), so the Stage 4 results still hold.

| Opponent | Matches | Failures | Won | Average match | Longest match | Slowest reply |
|---|---|---|---|---|---|---|
| Random | 250 | 0 | 250 | 6.5 s | 10.7 s | 34 ms |
| Random rivals | 250 | 0 | 249 | 8.2 s | 11.7 s | 41 ms |
| Pot-odds bot | 250 | 0 | 250 | 9.0 s | 11.4 s | 57 ms |
| Maniac | 250 | 0 | 250 | 11.3 s | 15.1 s | 59 ms |
| **Together** | **1,000** | **0** | **999** | | | |

During the maniac matches I was running other heavy work on the same machine, which explains the 15.1 s. I repeated 60 of them on a quiet machine: 0 failures, 9.5 s on average and 11.3 s at most.

## What slowed us, and what I fixed

The full list with times is in `REHEARSAL.md`. The four that mattered most:

1. **I chose improvements on only four opponents**, and the gate refused the result: 40 minutes lost. Comparisons now use the whole pool by default.
2. **Waiting for matches** took about 145 of the 177 minutes. There is now a quick gate for interim uploads, shorter experiments, and the gate stops as soon as the verdict is certain.
3. **The arena ran out of memory** after hundreds of matches. Fixed.
4. **A bug gave away the wrong card in every last exchange**, and the bot still won all its matches against weak bots. Now a set of tests runs for any new game at once, and one command shows every hidden error.

## A third game, to check the playbook

Two known games prove little about an unknown one. So I made a practice game from the organisers' engine: four private cards each, exactly two of which must be used. It exposed gaps that Anaconda had not:

- The playbook promised support for such games, but the bots could not do it yet. They can now.
- Our "safe first upload" had started to need numpy. Now it needs nothing but Python again, and a test makes sure of it.
- One rarely used estimate crashed for hands of four cards.

**Then I followed `PLAYBOOK.md` word for word** in a fresh copy of the project, as if this game had just been published:

| Step | Finished after |
|---|---|
| Rules described, tests for any game pass | 1:08 minutes |
| Safe bot accepted (100 real-engine matches, 0 failures) | 1:47 |
| Tables solved | 4:13 |
| Main strategy accepted by the quick gate | 29:46 |

Against the six held-out opponents it won 80 of 84 matches. This shows that the commands and tools work for a new kind of game. It does not show how long the thinking takes: I knew this game already, and it has no new special phase.

The four-card bot in the real engine:

| Four-card bot | Matches | Failures | Won | Longest match |
|---|---|---|---|---|
| Real engine, random rivals | 40 | 0 | 37 | 11.7 s |
| Real engine, maniac | 40 | 0 | 40 | 11.8 s |
| Real engine, random rivals, crowded machine | 32 | 0 | 22 | 16.9 s |

In the arena it won chips against all six pool opponents I tried, but only 9 of 12 matches against the pot-odds bot. It has had no tuning at all. My first version was much too slow (up to 17 s per match) and won only 29 of 40 against the random rivals, until I cut the work per decision by a third.

You can use the same tool to practise with a twist of your own: `tools/practice_game.py`.

## Checks on the toolkit itself

- All 493 tests pass in a fresh copy of the project, set up from the README with only the packed files.
- I broke 30 parts of the new code on purpose. The tests missed five of them, and all five gaps are closed.
- After all toolkit changes, both real bots still make exactly the same moves as their uploads (32 matches compared).

## For the organisers

Nothing new since Stage 0. Two places where an engine tells a player something they should not know are reported to the organisers and not described here. In the finals engine, the small blind also gets an extra turn after a limp and a check, which the written rules don't mention.

Our bots use none of these. In the extra turn we only check.

## Limits

- I wrote every opponent except Slumbot, and Slumbot plays only ordinary Hold'em. **So nothing outside my own bots has tested the Anaconda bot.**
- Times are from this machine. Yours or theirs may be slower: run `python -m tools.calibrate`. On a machine four times as crowded, the bots finished in 17 of the 20 seconds.
- Both bots need numpy. If it is not allowed, only the safe bot runs.
- The four-card game shows that the toolkit adapts, not that every twist is covered. `PLAYBOOK.md` lists seven twists from MIT's contests and what each would still need.
