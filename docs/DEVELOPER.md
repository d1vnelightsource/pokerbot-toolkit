# For developers

How the code is organised, how a decision is protected, and how to write a strategy. The [README](../README.md) has the overview and the commands.

## Where things are

| Path | What it holds |
|---|---|
| `toolkit/config.py` | Every limit and safety margin |
| `toolkit/safe.py` | The wrapper around every decision |
| `toolkit/clock.py`, `toolkit/guard.py` | Time sharing, and the hard stop |
| `toolkit/odds.py` | Win chances: table, exact or sampled, chosen by itself |
| `toolkit/evaluator.py` | Hand strength for any number of cards |
| `toolkit/tracker.py` | Follows the opponent's range through a hand, under two theories about them |
| `toolkit/behaviour.py`, `toolkit/opponent.py` | How a typical player acts, and what we have learned about this one |
| `toolkit/advisor.py` | The expected value of every action |
| `toolkit/simple.py` | Rules of thumb for a machine that is far too slow |
| `toolkit/blueprint.py`, `toolkit/solution_data.py`, `toolkit/worth_data.py` | The solved game: strategy and value of later betting |
| `toolkit/endgame.py` | Folding a safe lead home, and the price of risk. Off by default |
| `solver/` | The CFR solver and the simplified game |
| `arena/games.py` | The list of games. A new one needs one line here |
| `toolkit/start_table.py`, `toolkit/start_matrix.py`, `toolkit/start_places.py` | Stored strength of starting hands, for two, three and more private cards |
| `variants/` | One module per game: its rules, and how we play its special phases. The only place game rules may live. Start a new one from `variants/template.py` |
| `toolkit/knowledge.py` | Which hands they may hold, how good each is, and our chance against each. Games in which hands change bring their own version |
| `tests/test_every_game.py` | Checks that work for any game at once |
| `bots/core.py` | Our main strategy |
| `bots/regulars.py` | A population of rivals with random personalities, a new one in every match |
| `bots/frozen/` | Fixed copies of the opponents, so that improving the toolkit doesn't change them (`tools/freeze.py`) |
| `bots/versions/` | Every accepted submission, frozen. They join the opponent pool |
| `bots/held_out.py` | Opponents only the gate may play. Never tune against them |
| `arena/fast.py` | The organisers' engine and client in one process: fast and repeatable |
| `arena/luck.py` | Takes the luck of the deal out of chip results |
| `arena/official.py` | The organisers' engine over real sockets, as in the competition |
| `arena/ledger.jsonl` | Every acceptance attempt, passed or refused. Never edit it |
| `submit/` | The upload files. Only the gate changes them |

## How a decision is protected

1. Read the public state into a frozen `Obs`.
2. Work out a time budget. Each hand adds its fair share of the 11.5 s target, thinking spends it, and time the machine takes from us is set aside first. The budget also sets how hard the odds engine works. If the machine is so slow that even the least effort takes too long, the strategy plays some hands by rules of thumb (`toolkit/simple.py`) instead of running out of time.
3. Run the strategy. A hard timer stops it if it ignores its budget.
4. Make the answer legal. A repair never commits more chips than the strategy asked for, apart from rounding a small bet up to the minimum (at most one big blind).
5. If anything failed: check if legal, else fold. In a special phase, use the variant's harmless action (such as bid 0).
6. Tell the strategy what was really played, so its picture of the hand stays true.

## How a change gets accepted

On deals never used before, the change must:

1. play clean, on-time matches in the organisers' real engine,
2. beat the current submission,
3. beat every held-out opponent, and
4. win no fewer matches against any of them than the current submission does.

"Beat" means winning chips per hand with 95% confidence and at least half the matches. Results are checked up to four times, with stricter limits so that repeated checking doesn't let bad changes through.

Each set of deals is played twice with the seats swapped, and the two matches count as one result.

## Writing a strategy

Subclass `Strategy` in `toolkit/strategy.py`; `bots/pot_odds.py` is a complete small example.

- `on_hand_start`, `on_hand_end`: optional, once per hand. Call `super().on_hand_start(...)`.
- Take random numbers from `self.rng` and give `self.now` to the odds engine. The arena controls both, so matches can be repeated exactly.
- `decide(obs, budget)`: return an action. Pass `budget` to `odds.equity` and `budget.effort` to `tracker.see`, and the bot speeds up by itself when time runs short.
- `acted(obs, action)`: pass it on to the tracker. It carries the action really played.
