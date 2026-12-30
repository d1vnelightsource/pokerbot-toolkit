# Rehearsal: Anaconda Hold'em in four hours

**Finished after 2:57.** The bot was safe to upload after 2 minutes, played our main strategy after 21, and passed its first acceptance test after 42.

**It was not a blind test.** I had read the Anaconda rules in Stage 0, and the finals README describes the author's bot in two sentences. I opened none of the author's code, wrote all Anaconda code after the clock started, and did not reuse my own earlier test stub.

Writing code took little of the time. **About 145 of the 177 minutes went into playing matches.** So the fixes that matter most are those that need fewer or faster matches.

## What slowed us, and what I changed

| What slowed us | Cost | Fix |
|---|---|---|
| Choosing changes on four opponents, one of them our own previous version. The full gate then refused the result | About 40 minutes | Sweeps now use the whole pool by default |
| The gate kept playing although the verdict was certain, and always took over half an hour | Would have been 20 minutes more | It stops at the first clear failure. `--quick` for interim uploads |
| Out of memory: finished matches were never released, and big tables were loaded again for every match | 10 minutes | Both fixed, with a test |
| A detour into finer betting solutions that brought nothing | 20 minutes, crash included | Playbook: stop when differences are inside the interval |
| The bot gave away the wrong card in every last exchange, and still won 100% against weak bots | 12 minutes unnoticed | `tests/test_every_game.py` for any game, and a playbook rule to test obvious cases |
| The range tracker, strategy and adviser assumed a shared board and hands that never change | 3 minutes | These assumptions are now a part that each game can replace (`toolkit/knowledge.py`) |
| Thousands of errors inside the strategy, invisible because the wrapper covers them | 1 minute | `tools/tryout.py` shows every error and any hand |
| Every sweep took 13 minutes | Several times | Shorter matches with `--hands`, cheaper opponents |
| No tool to fit typical players to a new game | 4 minutes | `tools/fit_strangers.py`. In the end it did not help here, see below |
| A new game had to be entered in five files, and its first bot could not be registered | 2 minutes | One line in `arena/games.py`, and `--first` in the gate |
| The gate refused a bot that used exactly the 12 s target | 2 minutes | Thinking is now paced to end at 11.5 s |

## What we learned about the game, in order of value

1. **Count the hidden cards.** After the first exchange only four of the opponent's cards are unknown, and most cards that come back are ones we gave away. That one observation decided the design.
2. **A simple rule was nearly as good as the solver** for the first exchange. Looking ahead against sampled hands added 3.6 points (2.4 to 4.8) of showdowns won, all of it in the second and third exchange.
3. **The solved betting strategy is strong here.** Played on its own it won chips against all five pool bots we tried, unlike in Hold'em. So I added a way to use it as our baseline against opponents who look balanced. With little thinking time that clearly helps against the solver bot. But it could not be shown to beat our accepted version, so it is not in the upload.
4. **Fitting "typical players" to the game looked like a big gain and was not.** A version with it beat our previous one by 89 chips a hand (77 to 100). But against the tight bot the fitted players cost 31 chips a hand (17 to 44), and the same version was clearly worse against a held-out bot.

## The log

Times are hours:minutes since the clock started.

- 0:00  Clock starts. Reading the problem statement and the engine
- 0:00  Rules, engine and client package read
- 0:00  SLOWED: a new game must be made known in five files. Making one registry (arena/games.py)
- 0:01  Registry and variant module written
- 0:01  Safe bot (check and call, passes the first cards): 40 real-engine matches, 0 failures
- 0:02  First upload ready: submit/anaconda.py (100 real-engine matches, 0 failures)
- 0:03  Starting on what to pass. Quick version first: complete the kept cards at random, keep what does best
- 0:08  SLOWED: pool opponents judge a 7-card hand by sampling 4,000 hands at every decision (8-10 s a match)
- 0:08  Writing the offline solver for the exchanges: value of keeping any 4 or 5 cards, by self-play
- 0:12  Exchange solver converged in 3 rounds (113 s): only 50-51% against the simple rule. Looking for what is left to gain
- 0:15  FOUND: most cards that come back are our own gifts (1.5 of 2, then 0.86 of 1). After the first exchange only 4 cards are hidden. Look-ahead on sampled hands should beat averages
- 0:16  Look-ahead gains 3.6 +-1.2 points of showdowns won (2nd and 3rd exchange only). SLOWED: tracker, strategy and adviser assume a shared board and hands that never change. Moving those assumptions into a replaceable part
- 0:18  Refactoring done, Sneak Peek plays identically. Writing Anaconda's knowledge module and look-ahead
- 0:19  Knowledge module and look-ahead written
- 0:20  SLOWED: 14,000 exceptions in the strategy and no quick way to see one (the wrapper hides them well). Writing tools/tryout.py
- 0:21  Main strategy runs without errors and beats the tight bot. Now opponents: faster, and with different passing skill
- 0:22  Betting solved for three rounds in 12 s (tools/solve.py needed one new option)
- 0:28  Main strategy with solved tables measured against six opponents
- 0:28  SLOWED: the full gate needs over 30 minutes. Adding a quick setting for interim uploads
- 0:29  SLOWED: gate refused a bot that used the whole time target (12.0 s). Pacing now aims at 11.5 s for a promise of 12
- 0:32  Unit tests found a serious bug: in the last exchange the bot gave away the wrong card (two lists in opposite order). SLOWED: such mistakes don't show in results against weak bots
- 0:34  Fixed, solved again, quick gate started
- 0:34  SLOWED: the picture of a typical stranger was fitted for Hold'em with one-off scripts. Turning that into tools/fit_strangers.py
- 0:38  Typical player for Anaconda fitted by the new tool
- 0:42  Quick gate passed: v02_anaconda_core is the upload. Sweep of the main choices started
- 0:55  Sweep done (13 min): every part helps. Surprise: the pure solver bot holds us to a draw in this game
- 0:57  FOUND: the pure solver bot beats all six opponents in this game. New idea: play the solved mix, tilted by our own estimates (few extra lines)
- 1:10  SLOWED: a sweep of five settings takes 13 minutes; most time goes into slow opponents and full 1,000-hand matches
- 1:18  Baseline used as often as the opponent looks balanced: keeps the profits. Checking details with more deals
- 1:24  No gain from judging our own hand by theirs: dropped. Trying a finer betting solution (more bet sizes)
- 1:40  SLOWED (10 min lost): out of memory. The arena never released finished matches, and each bot loaded its 10 MB of tables again for every match. Fixing both
- 1:46  Finer betting solutions: no clear gain, keeping the simple one (20 minutes spent). Full gate for the improved version starts
- 2:07  REFUSED by the full gate: clearly worse than the current version against a held-out bot. The changes were chosen on four opponents only. Now comparing on the whole pool. SLOWED: the gate went on although the verdict was certain
- 2:16  Whole pool: the fitted typical players cost 31 chips a hand against tight and help nowhere else; the solved baseline helps. Trying a mixture
- 2:24  36 random rivals: 2 of 72 matches lost, ahead of every personality. Last sweep on the whole pool
- 2:29  Nothing clearly better: v02 stays. Certifying it in the real engine
- 2:43  Certified: 264 real-engine matches, 0 failures, 257 won, longest 10.9 s (17.1 s crowded). Pool table on check seeds
- 2:57  Pool table on check seeds: significantly above 50% against 12 of 12. CLOCK STOPS
