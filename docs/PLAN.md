# Pokerbot toolkit: plan

Status: **approved with the defaults in section 1.** All five stages are done. Results are in `STAGE1.md` to `STAGE5.md`, and the README has them on one page.

**What I read:** both problem statements, the bot API guide, both `engine.py` files, both `pkbot` packages, both `config.py` files and the READMEs. The top-level README describes the author's strategy in outline, so I have seen that much.
**What I did not open:** the author's bots, experiments, `tournament.py`, `analyze_auction.py` or the slide deck.

Reference is pinned at commit `c2f3d3c`. It has no licence file, so `reference/` is git-ignored and never published. The page it came from is no longer public, so you have a private copy of the files we need (`organisers-files.zip`).

---

## 1. Questions for you

### Needed before I start

| # | Question | Why it matters | What I'll do if you just say "go" |
|---|---|---|---|
| 1 | Are the engine/rule conflicts in section 2 settled the way I propose? | You asked me not to guess | The "Proposed" column |
| 2 | Is ranking by **match wins** or **chip margin**? | Decides the fold-out lock and how much variance we accept | Build the lock, leave it **off** |
| 3 | What may we submit: one file or many, size limit, Python version, numpy, eval7, compiled code? | Decides how tables ship and how fast the odds engine can be | One Python 3.12 file with numpy, nothing compiled. **The odds engine needs numpy** (it no longer needs eval7), so please confirm this one first |
| 4 | May I run the author's bots as **sealed sparring partners** (run, never read)? | They are the only strong opponents not built by me, so the best overfitting check we have | Not used |
| 5 | Do the ISTC rules allow AI-assisted code? | You have to defend this to judges | I assume you have checked |

### Can wait

| # | Question | Default |
|---|---|---|
| 6 | What CPU and OS is your machine? I can't measure your 12 s target from here | I ship `tools/calibrate.py`; you run it once and send me the number |
| 7 | "Win rate significantly above 50% against every pool opponent": does that include our own past versions? Two near-identical versions can't be told apart in any reasonable number of matches (section 4) | Fixed pool and held-out bots: strictly above 50%. Past versions: must not be significantly worse |
| 8 | Will you write a **secret variant** for the rehearsal? I have now read the Anaconda rules, so adapting to it won't be a blind test | I do Anaconda as asked, and flag that it isn't blind |
| 9 | Where should the code live? This cloud machine is temporary | Local commits only, and I send you files at each stage |
| 10 | If the match clock runs out, are only the remaining hands folded, as last year? | Yes. If it costs more, set `timeout_loses_match` in `toolkit/config.py` |

---

## 2. Where the engine and the written rules disagree

I confirmed each of these by running the organisers' unmodified code. A, B, D and G were run on both engines. C, E and F were run on prelims only; the finals code reads the same way.

| # | Written rule | What the engine does | Proposed |
|---|---|---|---|
| A | 20 s total per match | Prelims clock is **30 s** (`prelims/engine.py:26`); finals is 20 s | Use 20 s |
| B | 2 s per decision, else fold | **Not enforced.** A 3 s decision was accepted in both engines | Obey 2 s |
| C | Timeout = fold | Running out of time or hanging loses **the rest of the match**: every later decision becomes check or fold. A bot that hung at hand 10 finished at -4,497 | Treat a hang as the worst possible failure |
| D | Invalid action = fold | Becomes a **check if legal**, otherwise fold. Invalid bid = 0. Invalid pass = first n cards | Never rely on it; count any invalid action as a failure |
| E | Max raise = min(your chips, opponent's chips) | Also adds chips already bet this round. After 100 → 300 the rule gives 4,700 and the engine allows 5,000 | Follow the engine (`raise_bounds` is the official API) |
| F | Min raise = wager + call + max(BB, call) | Capped at all-in, so a short all-in is legal | Follow the engine |
| G | After limp and check, "both players check in a row" ends the round | Prelims ends the round. **Finals gives the small blind another turn**, including a raise (`finals/engine.py:139`) | Just check there. Never use it to raise unless the organisers say it is intended |

### Likely engine bugs

- **Two places where an engine tells a player something they should not know.** The details go to the organisers first, so they are not described here. Our bots don't use them: they read only the public `PokerState` and `GameInfo` fields, and a test enforces that.
- **The extra turn in the finals** (row G). We only check there.
- **Two mistakes in the bot guide** (not the engine). Its sample auction code, commented "always bid 10", is `max(10, my_chips)`, which bids your **whole stack**; `min` was meant. It also calls the first street `preflop`, but the code sends `pre-flop`, so a bot comparing with the guide's spelling never matches.

---

## 3. Measurements so far

Measured in this container (4 cores, Xeon 2.3 GHz, Python 3.12, eval7 0.1.10). Your machine will differ.

| What | Result | Consequence |
|---|---|---|
| Engine and socket overhead | 0.05 ms per query, about 0.35 ms per hand | Nearly all of the 20 ms per hand is ours to use |
| Full 1,000-hand engine match, trivial bots | 0.85 s prelims, 1.1 s finals | 1,000 full matches is practical |
| Same rules run in-process | 15,000 to 23,000 hands/s per core | Large arenas are practical |
| Monte Carlo in a plain Python loop | 485,000 samples/s | About 1,000 samples in 2 ms, or ±3 points of equity (95%) |
| Exact river, all 990 opposing hands | 0.38 ms | Always enumerate the river |
| eval7's built-in range Monte Carlo | 30 million samples/s | Very fast, but Hold'em only, so it's a special case and not the foundation |

**Match noise (standard deviation of a 1,000-hand match):**

| Pairing | SD in chips |
|---|---|
| caller v caller | 620 |
| maniac v caller | 5,600 |
| maniac v maniac | 127,000 |

In a wild game, an edge of 30 chips per hand still wins only about 60% of matches. So avoiding needless variance, and locking a lead if ranking is by wins, may be worth as much as better card play.

---

## 4. How we will know something works

- **Same cards, seats swapped.** The deck shuffle uses Python's global random generator, so it can be seeded. I reseed at the start of every hand from (match seed, hand number), through a wrapper that leaves the engine file untouched. The two swapped matches count as **one** sample, because their results are correlated.
- **Two arenas.** A fast in-process one built on the organisers' own `GameState` class, and the real engine over sockets for final certification. A test checks that they agree hand for hand.
- **Matches needed** to show a win rate above 50% (95% confidence, 80% power):

| True win rate | Matches |
|---|---|
| 70% | 47 |
| 60% | 194 |
| 55% | 783 |
| 52% | 4,903 |

- **Three separate seed ranges:** tuning, validation, and gate. A gate seed is used once, then retired.
- **Two opponent sets:** the tuning pool you listed, and held-out bots built on different ideas (slow-player, over-bettor, one that switches style mid-match, a CFR-table bot).
- **A ledger** records every gate attempt, including failures. With enough tries a bad change passes by luck, so the ledger shows how many tries each pass took.
- **Accept a change only if**, on fresh gate seeds, it plays clean matches in the real engine, beats the current version, beats every held-out bot, and wins no fewer matches against any of them than the current version does. (Stage 3 made this stricter than first planned.)

---

## 5. Structure

```
toolkit/        safe wrapper, clock, cards, equity, ranges, opponent model, strategy
  config.py     every limit: hands, stacks, blinds, clocks, safety margins
variants/       one file per game: deal, streets, special phases, showdown, safe default
bots/           our strategies, the opponent pool, held-out opponents, frozen past versions
arena/          match runner, round-robin, statistics, seed and gate ledger
solver/         offline CFR; exports compact tables
tools/          bundle for submission, calibrate, certify
tests/
```

**Everything that can change at launch lives in `variants/`.** A variant declares its hole-card count, board schedule, special phases (auction, exchange, draw), what each player can see, how showdown works, and a safe default for every action type. Nothing else may import a game rule.

---

## 6. Stages

Each stage ends with passing tests, a commit, and a short measured report to you.

### Stage 1: Safe bot
- One wrapper around every callback, including hand start and hand end, since both use the clock.
- Order: legality check, raise clamp, deadline, exception handling, then fallback (check, else fold; bid 0; a valid pass).
- Two time guards: calculations check a deadline themselves, plus a hard timer where the OS supports it. Windows lacks that timer, hence question 6.
- Three cost levels chosen from time left per hand left. Tables load before connecting, so loading doesn't use match time.
- **Passes when:** a bot that randomly crashes, stalls and returns nonsense still finishes matches with 0 invalid actions and 0 timeouts in both engines.

### Stage 2: Odds engine
- Any hole-card count, board size and set of known cards.
- Chooses between table, exact enumeration and Monte Carlo by counting the hidden combinations against the time left.
- Equity against a **weighted range**, updated by Bayes' rule after each opponent action, with a floor so no hand is ruled out by one odd play.
- **Passes when:** exact results match brute force and eval7, Monte Carlo falls within its stated error, and every method has a benchmark.

### Stage 3: Arena
- Section 4, plus your full report: match win rate, chips per hand, 95% intervals, worst matchup, slowest decision, total time, fallback count.
- **Passes when:** a bot against itself lands at 50% within error, a deliberately weakened bot is detected, and results are identical whatever the number of workers.

### Stage 4: Strategy
1. **Baseline:** pot odds, position, value bets, and bluffs in the ratio that makes the opponent indifferent.
2. **CFR on a simplified game.** I first check the solver on Kuhn poker (known value -1/18) and Leduc. We are 250 big blinds deep, so the simplified game must limit bet sizes and group hands. It will be an approximation, and it ships only if it beats the baseline at the gate.
3. **Opponent model:** starts at the baseline, and its influence grows with evidence up to a fixed cap. The test is a bot that plays one style for 300 hands and then flips.
4. **Lead lock:** folding out costs at most 10 per small blind and 20 per big blind, so the lead needed is `10 × SBs left + 20 × BBs left` (about 15 per hand). Off until you answer question 2.

### Stage 5: Rehearsal
- Sneak Peek end to end, then Anaconda against a logged 4-hour clock.
- No Anaconda-specific code before the clock starts.
- `PLAYBOOK.md` is written from the log of what slowed us.

### Final certification
- 1,000 full matches in the organisers' real engine: 0 crashes, 0 invalid actions, 0 timeouts, plus the pool win-rate table.
- At the 12 s ceiling this takes about 50 minutes across 4 cores, and longer against slow opponents.
- 0 failures in 1,000 matches means the true failure rate is below about 0.3% per match (95%), not zero.

---

## 7. Outside testing

The bot itself will never make network calls. This would be a separate test script.

- **Slumbot (usable):** a public heads-up no-limit Hold'em bot. Its site says the API is offered "so that researchers and hobbyists can test their bots". I made one test call and it worked. I found no published rate limit, so I would send one hand at a time.
- **Limits of that test:** Slumbot plays ordinary Hold'em at blinds 50/100 and 200 big blinds, not our variant at 250. It deals its own cards, so we can't replay a deal with seats swapped and results will be noisy. It checks our core betting only and does not count towards accepting a change.
- **MIT Pokerbots scrimmage server (not usable now):** its page says it opens on 4 January 2027 and shows only a staff login. It belongs to MIT's own course, so I would not count on access.
- I found no public page for ISTC Pokerbots 2027, so every limit here is last year's.

---

## 8. Main risks

| Risk | Response |
|---|---|
| The new variant breaks our assumptions | Variant contract, plus a rehearsal on a game I haven't seen (question 8) |
| Opponents I write share my blind spots | Outside opponents: question 4 and Slumbot |
| Their machine is much slower | 12 s target, cost level driven by the live clock, calibration script |
| A strategy looks good only on our pool | One-use gate seeds, held-out bots, public ledger |
| CFR takes too long for its value | It is optional: baseline plus opponent model must stand on its own |
