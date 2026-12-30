# Pokerbot toolkit

A toolkit for heads-up pokerbot competitions in which the poker variant is **secret until launch**. It is not a bot for one game. It adapts to a new game within hours and comes with three finished bots.

It was built for the ISTC Pokerbots, 18 to 24 January 2027.

**Contents:** [Results](#results) · [Set up](#set-up) · [First steps](#first-steps) · [Submit a bot](#submit-a-bot) · [How the bot works](#how-the-bot-works) · [A new variant](#a-new-variant) · [All commands](#all-commands) · [Project layout](#project-layout) · [Known limits](#known-limits)

## Results

| | Sneak Peek | Anaconda | Toss |
|---|---|---|---|
| The game | Hold'em with an auction (2026 prelims) | Seven cards, swapped three times (2026 finals) | Three cards, one thrown onto the board (MIT 2026) |
| Upload file | `submit/bot.py` | `submit/anaconda.py` | `submit/toss.py` |
| Full matches in the real engine | 1,000 | 264 | 364 |
| Crashes, invalid actions, timeouts | **0** | **0** | **0** |
| Won in those matches | 999 | 257 | 338 |
| Pool opponents clearly beaten | 13 of 13 | 12 of 12 | 11 of 12 |
| Worst matchup, matches won | Tight bot, 94% (81–100%) | Solver bot, 96% (73–100%) | Pot-odds bot, 71% (50–86%) |
| Opponents never used for tuning | 300 of 300 won | 72 of 72 won | 300 of 300 won |
| Longest match (limit 20 s) | 11.7 s | 10.9 s | 11.7 s |

A match has 1,000 hands. Ranges are 95% intervals. The matches in the real engine were mostly against random rivals and other simple bots. On a machine with four times the load, matches took up to 17 s, still without a failure.

As an outside check, the Sneak Peek bot's betting was tested against [Slumbot](https://www.slumbot.com), a strong public Hold'em bot. It came out about even: -0.25 big blinds per hand (-0.84 to +0.33).

## Set up

You need **Python 3.12** on Linux or macOS. On Windows, use WSL, because plain Windows has no hard timer.

**1. Get the project and install the packages:**

```bash
git clone https://github.com/d1vnelightsource/pokerbot-toolkit.git
```

```bash
cd pokerbot-toolkit
```

```bash
python3.12 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
```

**2. Add the organisers' files.** Their engines, their `pkbot` client and their rules have no licence, so they are not part of this repository. Unpack `organisers-files.zip` in the project folder. If you have the original package instead, copy its `prelims`, `finals` and `docs` folders to `reference/iit-pokerbots-2026/`.

Then check that the files are the right ones:

```bash
sh tools/fetch_reference.sh
```

It must end with `reference ready`.

**3. Run the tests** (about 10 minutes; a few check timing, so don't run anything heavy alongside):

```bash
python -m pytest -q
```

## First steps

**Watch the bot play** 200 hands and see two of them in full:

```bash
python -m tools.tryout --bot bots.core:Core --against regulars --hands 200 --show 2
```

**Play it against the whole pool** of opponents, quickly:

```bash
python -m tools.arena --bot submit/bot.py --pairs 5 --effort MINIMAL
```

**Check an upload file** in the organisers' real engine for failures and speed:

```bash
python -m tools.certify --stage prelims --bot submit/bot.py --opponent bots/frozen/prelims_random.py --matches 20
```

All tools take `--stage prelims`, `anaconda`, `toss` or `omaha`. The last two are practice games made from the organisers' engine. Create them once:

```bash
python -m tools.practice_game toss
```

```bash
python -m tools.practice_game omaha
```

## Submit a bot

1. Take the file from `submit/`. Each is a single file with everything inside.
2. It needs Python 3.12, numpy and the organisers' `pkbot` folder beside it, nothing else. If numpy is not allowed, only the safe bot runs (`bots/versions/v01_prelims_check_call.py`).
3. To start it in the organisers' engine by hand, copy it into their `bots` folder, enter its path in their `config.py` and run `python engine.py`.

**If matches are ranked by wins and not by chips**, switch on "fold a safe lead home" in a copy of the upload file. That won 84% of Sneak Peek matches (74–90%) against the same bot without it, at the cost of about 7 chips per hand:

```bash
sed 's/ranking_by_wins: bool = False/ranking_by_wins: bool = True/' submit/bot.py > bot_by_wins.py
```

## How the bot works

1. **What may they hold?** It lists every hand the opponent may have and updates the odds of each after every action.
2. **How will they react?** For each of those hands it predicts the reaction to a check, a call or a bet of each size.
3. **Which action wins the most chips on average?** That one is played, with some variation when several are about equal.
4. **Who is this?** It learns how the opponent plays, within limits, so that a deceptive one can't lead it far astray.
5. **Safety:** a wrapper checks every answer and the clock. Whatever goes wrong becomes a check or a fold, never a forfeit.

What later betting is worth, and how a balanced player acts, comes from a simplified version of each game that was solved beforehand (CFR+).

[`docs/STRATEGY.md`](docs/STRATEGY.md) explains every choice so that you can defend it in front of judges.

## A new variant

[`docs/PLAYBOOK.md`](docs/PLAYBOOK.md) is the plan for launch day, step by step. After steps 3, 7 and 9 there is something to upload. We timed two rehearsals:

| | Anaconda | Toss |
|---|---|---|
| Safe bot ready | 0:02 | 0:01 |
| Main strategy accepted | 0:42 | 0:25 |
| Final bot certified | 2:43 | 2:41 |

Neither was fully blind: the rules were known beforehand.

## All commands

| What | Command |
|---|---|
| One match with every error and some hands shown | `python -m tools.tryout --bot bots.core:Core --against regulars --show 2` |
| A bot against the pool | `python -m tools.arena --bot bots.core:Core --pairs 25` |
| Compare settings on the same deals | `python -m tools.sweep --bot bots.core:Core --try "TRUST=0.85"` |
| Do we judge our chances correctly? | `python -m tools.measure_reading --against tight,regulars` |
| Let a change become the upload | `python -m tools.gate --strategy bots.core:Core --name core3 --why "what changed"` |
| Failures and speed in the real engine | `python -m tools.certify --stage prelims --bot submit/bot.py --opponent bots/frozen/prelims_random.py` |
| Solve the simplified game again | `python -m tools.solve` |
| How fast is this machine? | `python -m tools.calibrate` |

Every tool explains itself with `--help`.

**Only the gate may change the files in `submit/`.** On deals never used before, a change must play clean matches in the real engine, beat the current upload, beat six opponents that were never used for tuning, and do no worse against any of them. Every attempt is recorded in `arena/ledger.jsonl`, whether it passes or not. Use `--first` for the first bot of a new game, `--quick` against the clock, and `--same-play` for clean-ups that must not change a single move.

## Project layout

| Path | What it holds |
|---|---|
| `submit/` | The upload files |
| `variants/` | One module per game: its rules and how we play its special phases. Start a new one from `template.py` |
| `toolkit/` | The bot's parts: safety wrapper, clock, odds, reading of hands, opponent model, choice of action |
| `toolkit/config.py` | **Every limit in one place:** hands, stacks, blinds, times |
| `bots/` | Our strategy (`core.py`), the opponents, and every accepted version |
| `solver/` | The offline solver |
| `arena/` | Match runner, statistics, list of games (`games.py`), record of all attempts |
| `tools/` | The commands above |
| `tests/` | About 550 tests. `test_every_game.py` works for any new game at once |
| `results/` | Raw measurements behind every number |
| `docs/` | Strategy, playbook, plan, and a report for each stage |

| Document | What it is |
|---|---|
| [`docs/PLAYBOOK.md`](docs/PLAYBOOK.md) | Launch day, step by step |
| [`docs/STRATEGY.md`](docs/STRATEGY.md) | How the bot decides, and why |
| [`docs/DEVELOPER.md`](docs/DEVELOPER.md) | Every module, and how to write a strategy of your own |
| [`docs/REHEARSAL.md`](docs/REHEARSAL.md), [`docs/REHEARSAL2.md`](docs/REHEARSAL2.md) | The two timed rehearsals and what slowed us |
| [`docs/PLAN.md`](docs/PLAN.md) | The plan, and where the organisers' engine and rules disagree |
| `docs/STAGE1.md` to `docs/STAGE5.md` | What was built and measured in each stage |

## Known limits

- **All opponents except Slumbot were written for this project.** Real rivals may do things none of them do.
- **The limits are last year's** (1,000 hands, stacks of 5,000, blinds 10/20, 20 s per match). Change them in `toolkit/config.py`.
- **On a very slow machine** the bots play some hands by rules of thumb. Toss suffers most: with four times the load it won 61% (49–72%) against random rivals instead of 99%.
- **The opponent model in the source is newer than two of the uploads.** It passed the gate for Toss only. For Sneak Peek and Anaconda the accepted files in `submit/` still contain the older model.

## Rules of the project

No network calls, no engine exploits, and no reading of the opponent's process or files. A test checks the upload files for that. Where the engines and the written rules disagree is listed in [`docs/PLAN.md`](docs/PLAN.md). Bugs that could give someone an unfair advantage go to the organisers first and are not described there. The bots don't use them.

The strategy is our own work. No code of other bots was copied or read. The project was built with the help of an AI assistant (Claude Code).

There is no licence yet, so all rights are reserved.
