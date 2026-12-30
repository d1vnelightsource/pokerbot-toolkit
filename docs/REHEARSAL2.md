# Second rehearsal: the game of MIT Pokerbots 2026 in four hours

**Finished after 3:02.** A safe bot was accepted after 1 minute, the main strategy after 25, and the final bot was certified after 2:41.

**The game:** three private cards each. After a flop of two cards, first the big blind and then the small blind throw one private card onto the board, face up. Turn and river follow. I built it from the organisers' engine and checked it against MIT's own: 3,000 hands played out identically in both.

**Not fully blind:** I had read the rules and built the engine before the clock started, and had one idea already (a thrown card still counts for its owner).

## Result

| | |
|---|---|
| Real engine | 364 matches, 0 failures, longest 11.7 s |
| Against our own version from minute 25 | 94 of 100 won, +79 chips a hand (70 to 88) |
| Opponents never used for tuning | 300 of 300 won |
| Pool, on new deals | 11 of 12 clearly beaten. The pot-odds bot: 71% of 24 matches (50% to 86%), +20 chips a hand (8 to 32) |
| Machine with four times the load | 0 failures, but only 39 of 64 won against random rivals |

## What was worth the most

1. **Measuring starting hands in the real game.** Our usual table, from random boards, put small pairs in the worst quarter. They belong in the best third. With the right table: +65 chips a hand (44 to 85) against the version before.
2. **A flaw in our opponent model, for all games.** We took everyone's hands for average, although weak ones had been folded, and so called too many bets. Fixed, together with learning how often they bet their best hands: better against all six opponents measured, clearly so against four of them (12 to 46 chips a hand).

## What slowed us, and what I changed

| What slowed us | Fix |
|---|---|
| Simple pool bots crashed silently, because the board changes its size. They would have been far too easy to beat | The tests for every game now watch the pool bots, too |
| One wrong number made every bot compute a table while loading: 7 seconds per bot and match | Fixed, and a test makes sure that bots are ready at once |
| Workers of a stopped experiment kept running and took half of the machine | They now stop with their program |
| Simple bots compared themselves with all 18,424 hands at every decision | They now use a sample, and a test limits their time |

## The log

Times are hours:minutes since the clock started.

- 0:00  Clock starts. The engine is ready and checked against MIT's own; I know the rules and had one idea already: a thrown card still counts for the one who throws it
- 0:01  Rules written; both engines and our reading of the client agree
- 0:01  First safe upload accepted: 100 real-engine matches, 0 failures
- 0:02  Plan: throw the card that helps them least (their hand after it, looked ahead over what they may hold); their throw tells us about the two cards they kept; afterwards it is Hold'em with a bigger board
- 0:05  Throwing rule and knowledge module written; main strategy plays its first hands
- 0:06  SLOWED: without a stored table every bot learns the starting hands while loading, 1-2 s each. The table comes next
- 0:08  Starting hands and betting solved (2 minutes). Trying it against the pool while I write tests
- 0:10  SLOWED: simple pool bots crash silently here (the size of the board changes) and would have been far too easy to beat. The any-game tests only watched the main strategy. Fixing both
- 0:11  Tests pass (22 for this game). Quick gate for the main strategy starts
- 0:14  Measured on 6,000 deals: throwing by the table beats a random card by 5.2 points of showdowns, looking ahead adds 1.2 (0.9 to 1.5), more so for the small blind. More sampling adds nothing
- 0:14  Next: chances before the flop come from a handful of random boards. Building a table between all 1,755 kinds of three-card hands
- 0:25  Quick gate passed: v02_toss_core is the upload (won 100% against all six held-out bots, 84 matches)
- 0:31  FOUND: the simple table of starting hands is wrong for this game. Small pairs are far better than it says (opponents throw low cards): 2-2-3 wins 54% against a random hand. New table measured in the real game, checked by an independent simulation
- 0:35  Table in, betting solved again: 8 s a match at full effort instead of 20. Sweep of the main choices on the whole pool starts
- 0:39  SLOWED: every bot computed a table while loading, 7 s per bot and match, because of one wrong number. Most of the time of every experiment went into that. Fixed, with a test for every game
- 0:45  SLOWED: workers of a stopped sweep kept running and took half of the machine. They now stop with their parent
- 0:50  While the sweep runs: some pool bots now throw simply their lowest card, so that not all of them think like us
- 0:51  SLOWED: simple pool bots compared themselves with all 18,424 hands at every decision, 12-18 s a match. A sample is enough
- 1:01  Sweep done (9 minutes): 65 chips a hand better than the accepted version; every part helps; playing the solved mix (firmness) hurts here. Weakest matchup: the pot-odds bot
- 1:04  FOUND, and not only for this game: against opponents who never bluff we overrate our chances when they bet (we say 38-46%, truth 27-28%), and it does not improve during the match
- 1:06  CAUSE: 'they bet 32% of the time' was read as 'the best 32% of all hands'. But weak hands are folded earlier, so their hands are better than average by then, and the true cut-off is higher. Fixing the opponent model (all games)
- 1:10  The model now knows how their hands are spread, and counts weak hands that did not bluff. Checking what it is worth in chips
- 1:19  Knowing how their hands are spread: +16 chips a hand against tight (3 to 28), +37 against adaptive (4 to 70). Counting held-back bluffs: no difference, dropped. Trying to learn how often they bet their best hands
- 1:28  Learning how often they bet their best hands: +74 chips a hand against our accepted version (37 to 111), +36 against bluff-heavy (17 to 56). With the spread of hands, better against all six than the old model. Full gate starts
- 2:22  Full gate passed: v03_toss_core2 is the upload. 94 of 100 matches and +79 chips a hand (70 to 88) against v02, 300 of 300 against the six held-out bots. Certifying it in the real engine
- 2:41  Certified: 364 real-engine matches, 0 failures, longest 11.7 s (17.0 s crowded). Weak spot: only 39 of 64 won on the crowded machine, where it plays many hands by rules of thumb. Pool table on check seeds
- 3:02  Pool table on check seeds: significantly above 50% against 11 of 12. The pot-odds bot is the exception: 71% of 24 matches (50% to 86%), +20 chips a hand (8 to 32). CLOCK STOPS
