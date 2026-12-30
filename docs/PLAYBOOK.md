# Playbook: from a new variant to a strong bot

Follow the steps in order. **After steps 3, 7 and 9 you have something to upload**, so you can stop at any point. The times are from our two rehearsals, on 4 cores: Anaconda (last year's finals) and Toss (MIT's 2026 game). Writing code took little of that time. Waiting for matches took most of it.

| Steps | Result | Anaconda | Toss |
|---|---|---|---|
| 1 to 3 | A safe bot is uploaded | 0:02 | 0:01 |
| 4 to 7 | The main strategy is tuned to the game and uploaded | 0:42 | 0:25 |
| 8 and 9 | Improvements tried, final bot certified | 2:43 | 2:41 |

If I (Claude) work with you on launch day, give me the organisers' files and say "new variant, follow PLAYBOOK.md". Your part is then the checklist in step 1 and the questions to the organisers.

## Before launch day

- [ ] Ask the organisers: **Is numpy allowed? Are matches ranked by wins or by chips?** Also: one file or several, the size limit (ours need 230 to 400 KB), the Python version, and what a timeout costs.
- [ ] Set up the project and run all tests (`README.md`).
- [ ] Run `python -m tools.calibrate` on the machine you will use, and once more on launch day.

## Step 1. Put the game in place

1. Copy the organisers' files into `reference/<game>/`: `engine.py` and `bots/pkbot/`. Never edit them.
2. Add one line for the game to `arena/games.py`.
3. Read the statement and the engine **side by side**. All of these changed or were in doubt last year:

| Check | Where to put it |
|---|---|
| Hands, stack, blinds, total and per-move time | `toolkit/config.py` |
| What the engine really does with an invalid move or a timeout | Nowhere, but report it if the rules say otherwise |
| Smallest and largest raise | Nowhere: the bot asks the engine's `raise_bounds` |
| Who acts first in each round? Does anyone get an extra turn? | `acts_first` and `limp_reopens` in the variant |
| Does the engine tell a player something it should not? | Report it. **Never use it** |

If the engine and the rules disagree, write it down and ask. Don't guess.

## Step 2. Describe the rules

```bash
cp variants/template.py variants/mygame.py
```

Fill in cards, streets and special actions. Street names must match the organisers' client exactly. Then run the checks that work for any game:

```bash
python -m pytest -q tests/test_every_game.py
```

They also watch the pool bots. In a new game these can crash silently or be very slow, and then every result against them is worthless.

## Step 3. Upload something safe

```bash
python -m tools.gate --stage mygame --first --strategy bots.check_call:CheckCall --name check_call --why "first safe upload"
```

This plays 100 matches in the real engine and then writes the upload file named in `arena/games.py`. This bot needs nothing but Python, not even numpy.

## Step 4. What kind of game is it?

| The game has | What to do |
|---|---|
| Two private cards that never change, and shared cards | Nothing. Everything works already |
| Three or four private cards, or a rule like "exactly two must be used" | Set `hole_cards` and `use_hole`. Step 6 makes the tables |
| Other betting rounds | Set `rounds`. Step 6 makes the tables |
| An extra phase: auction, choice, side bet | Write its `SpecialPlay` (step 5) |
| Private cards that change, are swapped or thrown away | Also write its `knowledge`. Follow the example in `variants/anaconda.py` |
| Another ranking of hands | Give the variant its own `showdown`, with the methods of `Showdown` in `toolkit/evaluator.py` |

**Then think for five minutes before writing code.** Two questions were worth more than anything else in our rehearsals:

1. *Which cards are hidden from us, and when?* In Anaconda only four are left after the first exchange.
2. *What does a choice really change?* In Toss a card thrown onto the board still counts for its owner. So we never lose anything by throwing, and all that matters is how much it helps the opponent.

### Twists that another contest used

Your organisers' 2026 prelims were close to MIT's 2024 game, so MIT's other twists are worth knowing:

| MIT Pokerbots | Twist | How far the toolkit is |
|---|---|---|
| 2026 | Three private cards; after the flop each player throws one onto the board | **Ready:** `variants/toss.py`, from our second rehearsal |
| 2025 | Each player has a "bounty" rank that pays extra if it shows up in a won hand | Needs a change to how the adviser counts winnings |
| 2024 | Auction for an extra private card | Bidding is ready. Needs a `knowledge` for the third card |
| 2023 | The board can grow beyond five cards | Needs an estimate of the final board |
| 2022 | Private cards are sometimes swapped at random | Needs a `knowledge` |
| 2021 | Six cards each, split over three boards | Not covered: several pots at once |
| 2020 | The ranks of the cards are secretly shuffled for the whole match | Needs its own `showdown`, and a way to learn the order |

## Step 5. Play the special phase well

Work from cheap to expensive, and measure each step before the next:

1. **Something harmless**, such as bid 0.
2. **A simple rule.** Try every choice, fill in unknown cards at random, keep the best on average. For Anaconda's first exchange this was nearly as good as an offline solver.
3. **A trial.** Let the bot choose at random and compare the results by choice. That is how the auction bids were found.
4. **Look ahead** against the hands they may hold (`Tosser` in `variants/toss.py` is the shorter example).

Compare the rules on the same few thousand deals, with all cards known at the end. That takes a minute and is far more precise than playing matches. `solver/toss_rules.py` is the example.

This plays one match and shows hands and every hidden error:

```bash
python -m tools.tryout --stage mygame --bot bots.core:Core --against regulars --hands 200 --show 3
```

**Write a test for every obvious case**, such as "keep four aces". Our worst bug gave away the wrong card in every last exchange and still won all matches against weak bots. Only a test showed it.

## Step 6. Make the tables

They say what later betting is worth, and how a balanced player acts. For two private cards (under two minutes):

```bash
python -m tools.solve --shown 0,3,4,5 --out variants/mygame_solution.py --worth variants/mygame_worth.py
```

For three or more (about three minutes), here with "exactly two must be used":

```bash
python -m tools.solve --shown 0,3,4,5 --hole 4 --use-hole 2 --start variants/mygame_start.py --out variants/mygame_solution.py --worth variants/mygame_worth.py
```

**If players choose cards on the way, measure the starting hands in the real game** and not with random boards (`python -m solver.toss --chances ...` is the example). In Toss, small pairs are among the better hands, because opponents throw low cards. A table from random boards had put them in the worst quarter.

`--shown` lists the shared cards in each betting round. If hands change, pass a function that measures how they move instead (`--moves`, see `solver/exchange.py`). At the end it prints the lines to add to the variant.

## Step 7. Upload the main strategy

```bash
python -m tools.gate --stage mygame --quick --strategy bots.core:Core --name core --why "main strategy"
```

This took 8 minutes for Anaconda, 14 for Toss and 25 for a game with four private cards.

## Step 8. Improve, one question at a time

```bash
python -m tools.sweep --stage mygame --bot bots.core:Core --hands 500 --try "EXPERT=False" --try "TUNING=Tuning(faith=0.0)"
```

Ask these first:

1. **Does every part help here?** The example above switches off two of them. Do the same with your special play.
2. **How good is the pure solver bot** (`bots.blueprint_bot:BlueprintBot`)? If it beats the pool, try `firmness = 0.2` in the variant: we then play the solved strategy as often as the opponent looks balanced.
3. **What do the biggest losses look like?** Read them with `tools.tryout`.
4. **Are we right when they bet?** `python -m tools.measure_reading --stage mygame --against tight,pot_odds,regulars` compares the chance we believed in with the real one.
5. **Do typical players act differently here?** `python -m tools.fit_strangers --stage mygame --out variants/mygame_people.py` measures it. In Anaconda the result looked great in one matchup and was a step back overall, so test it on the whole pool.

Rules that keep us from fooling ourselves:

- A difference inside its interval is not a difference. Keep the simpler version.
- Compare on the whole pool, never only on a few opponents. That mistake cost us 40 minutes.
- Confirm a winner with `--seeds check` before you believe it.
- Never use the held-out bots' results to decide what to change.
- Start long runs in the background and write tests meanwhile.

## Step 9. Final upload

The full gate (up to 45 minutes) decides whether the new version replaces the old one:

```bash
python -m tools.gate --stage mygame --strategy bots.core:Core --name final --why "what changed"
```

Then certify the upload in the real engine, once at normal load and once crowded:

```bash
python -m tools.certify --stage mygame --bot submit/mygame.py --opponent build/arena/mygame_regulars.py --matches 200
```

```bash
python -m tools.certify --stage mygame --bot submit/mygame.py --opponent build/arena/mygame_regulars.py --matches 64 --workers 16
```

If matches are ranked by wins, let the bot fold a safe lead home. In Sneak Peek that turned an even match into 84% wins (74% to 90%). It costs some chips, so the gate, which judges by chips, would refuse it. Switch it on in a copy of the accepted file instead, and certify that copy:

```bash
sed 's/ranking_by_wins: bool = False/ranking_by_wins: bool = True/' submit/mygame.py > mygame_by_wins.py
```

## If something goes wrong

| Problem | Do this |
|---|---|
| The new version loses or fails | Upload the previous one. All are in `bots/versions/` |
| The strategy makes errors | `tools.tryout` prints them in full. The wrapper keeps every move legal meanwhile |
| It is slow | Look at "s per 1000 hands" in `tools.tryout --effort MINIMAL`. That must stay well under 12, because it is the least the bot can do before it falls back to rules of thumb |
| The process is killed | Memory. Big tables must load once per process, like `exchange_tables` in `variants/anaconda.py` |
| numpy is forbidden | Only the safe bot of step 3 works without it. Changing that would take days, not hours, so ask before launch day |
| No time left | Stop at the last accepted upload. An untested change is worth less than a tested old one |

## Practise it

This makes a game the toolkit had never seen, with four private cards. Its variant file is `variants/omaha.py`:

```bash
python -m tools.practice_game omaha
```

`python -m tools.practice_game toss` makes MIT's 2026 game in the same way (`variants/toss.py`). You can add your own twist to `tools/practice_game.py`.
