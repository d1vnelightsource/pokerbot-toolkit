# Stage 2 report: fast odds engine

**Result:** the odds engine works for any hole-card count, board size and set of known cards. It is exact when that fits the time, and otherwise states its own error honestly. A simple bot built on it had **0 failures in 564 full matches** across both engines and beat our current submission 100 to 0.

`submit/bot.py` is still the check-and-call bot. Replacing it waits for the Stage 3 acceptance test, as you asked.

Measured on the 4-core development container. Raw output is in `results/stage2/`.

## Speed and accuracy

| Situation | Method | Time | 95% error |
|---|---|---|---|
| Hold'em, before the flop | stored table | 0.03 ms | ±0.1 points |
| Hold'em, river | exact, 990 hands | 0.09 ms | none |
| Hold'em, turn | exact, 47,610 combinations | 1.3 ms | none |
| Hold'em, flop | sampled | 1 ms | ±0.8 points |
| Hold'em, flop | sampled | 4 ms | ±0.4 points |
| Hold'em, flop | exact, 1.17 million combinations | 30 ms | none |
| Seven cards each, no board | sampled | 2 ms | ±0.4 points |
| Omaha (must use two hole cards), flop | sampled | 4 ms | ±3 points |

- About 50 to 60 million hands evaluated per second. Calling eval7 from Python managed 3 million.
- The stated 95% error held in 97% to 100% of 10,000 checks against exact answers.
- Exact results match a separate brute-force program written with eval7. The evaluator matches the known counts for all 2,598,960 five-card hands.

## Does reading the opponent's actions help?

Simulated spots on the flop, turn and river. "Gain" is how much better we predict the showdown than when ignoring the action.

| Opponent | Average gain | Worst single spot |
|---|---|---|
| Tight | +16.1% ± 1.7 | +6% |
| As our model expects | +15.1% ± 2.0 | +6% |
| Bluff-heavy | +6.6% ± 2.3 | +2% |
| Maniac | -1.7% ± 2.6 | -4% |
| Acts at random | **-9.1% ± 2.7** | **-20%** |

These opponents are simulated with the same general shape as our model, so real ones may be harder to read. Correcting for that is the job of the Stage 4 opponent model.

## Full matches in the organisers' engine

1,000 hands each, 20 s clock, every match different.

| Bot | Opponent | Engine | Matches | Failures | Won | Longest match |
|---|---|---|---|---|---|---|
| Pot-odds bot | random | prelims | 200 | 0 | 200 | 6.3 s |
| Pot-odds bot | random | finals | 200 | 0 | 200 | 7.2 s |
| Pot-odds bot | our submission | prelims | 100 | 0 | 100 | 7.3 s |
| Pot-odds bot, **crowded machine** | random | prelims | 64 | 0 | 64 | **12.2 s** |
| `submit/bot.py` | random | prelims | 1,000 | 0 | 502 | 0.8 s |
| Sabotaged bot | random | both | 200 | 0 | 0 | 8.0 s |

- True failure rates (95%): at most 0.38% for the submission, 1.9% per engine for the pot-odds bot, 3.7% per engine for the sabotaged bot.
- "Crowded" means 16 matches at once on 4 cores.
- The random bot and the check-and-call bot are weak. Winning every match against them says little about strong opponents.

## What testing caught

| Problem | How it showed | Effect of the fix |
|---|---|---|
| "Cheaper" levels were not cheaper, and a hungry bot could burn its time early | A crowded machine used 18.2 s of the 20 s bank | Now 12.2 s, with no lost decisions |
| The opponent tracker recorded what the bot asked for, not what was played | Wrong history in half the hands of a misbehaving bot | The wrapper now reports the real action |
| Hand strength was on the wrong scale before the river | A raise hardly changed the range | Hands are now ranked by their place on every street |
| After the opponent showed an ace, ace-two counted as their worst hand | Found on review | Hands are compared with all hands, not just those with the ace |
| eval7's "exact" function is wrong before the river | Disagreed with brute force and with eval7's own sampling | We don't use it |

I also broke 49 things on purpose. The tests missed three, and each now has a test or is gone from the code.

## Design choices you may be asked to defend

| Choice | Reason |
|---|---|
| Cards are single bits in one 64-bit number | Joining hands and boards is one operation, and any number of cards works |
| We trust our reading of a stranger at 50% | Best average of the values tried across the five opponent types. 25% gains a little less but has a far milder worst case (-5%) |
| No hand is ever ruled out | One odd play can lower a hand's weight, never remove it |
| Each hand gets an equal share of thinking time | Otherwise early hands use it up, and a machine that slows down later costs us the match |
| When time runs short we play on at minimal effort instead of folding | A hand folded for lack of time costs the same as one we fold ourselves. In simulations we really play 1,000 hands instead of about 650 when a crowd comes and goes |

## Limits

- **It needs numpy.** If ISTC doesn't allow numpy, this engine has to be rewritten and will be far slower.
- Omaha-style games get only about 1,000 samples in 4 ms. If the variant is one, that needs work first.
- Games that change the hand rankings or remove cards from the deck (short deck, wild cards, lowball) need changes to the evaluator.
- In exchange games, how the opponent's range changes when cards are passed is not handled yet. That belongs to the variant module.
- Sampling stops on time, so two runs with the same seed can differ slightly. Stage 3 needs a fixed-work mode to give identical results.
