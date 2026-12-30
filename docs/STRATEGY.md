# How the bot decides, and why

Written so that you can defend every choice in front of judges. `STAGE4.md` has the measurements behind it.

## The idea in one paragraph

Every decision answers one question: **which action wins the most chips on average against the hands this opponent probably holds?** The bot lists every hand the opponent could have, with a probability for each, and updates the list after every action. For each of our options it predicts how each of those hands would react, works out the average result in chips, and plays the best option.

## Step by step

**1. What might they hold?** (`toolkit/tracker.py`) We start with every possible hand, equally likely. Each action they take makes some hands more likely and others less. Cards we can see are ruled out, and a card won in the auction must be part of their hand.

**2. How do we stand against each of those hands?** (`toolkit/odds.py`) We compute our chance to win against every one of them: from a table before the flop, exactly on the turn and river, by sampling on the flop.

**3. How will they react?** Two theories run side by side (`toolkit/theories.py`):
- *A player with habits*: how often they bet, raise, fold and bluff, and how big they bet, learned from what they do.
- *A balanced expert*: plays the strategy we solved offline.

Each theory keeps its own list of likely hands. After every action and every showdown, the theory that predicted it better gains weight.

**4. What is each action worth?** (`toolkit/advisor.py`)
- *Fold* is worth 0.
- *Call* is our share of the pot minus the price.
- *Bet or raise* adds up three cases: they fold and we take the pot, they call, or they raise.
- *Check* looks one step ahead: they may bet, and then we could fold, call or raise.

"Our share of the pot" is not just the chance to win. With betting still to come, strong hands win more than their chance and weak hands less, and acting last helps. How much is read from curves computed by our solver.

**5. Choose.** The best action is played. If others are nearly as good (within a few percent of the pot), one of them is sometimes played instead, which makes us harder to read and costs little.

**6. The auction** (`variants/sneak_peek.py`) has its own module, because it exists only in this game.
- The price goes into the pot, so it is cheap for whoever is likely to win that pot. A trial with random bids showed a card helps strong hands most, so strong hands bid more.
- The winner pays the *loser's* bid. If someone always outbids us, we push our bid up to make them pay, and stop as soon as it costs us.

**7. Safety.** Every answer passes the wrapper from Stage 1, so an error or a slow decision becomes a check or a fold, never a forfeit. On a slow machine the bot calculates less, and on a very slow one it plays some hands by simple rules of thumb, so that it always finishes in time.

## Choices you may be asked to defend

| Choice | Reason |
|---|---|
| Expected value instead of rules such as "raise above 70%" | Position, pot odds, value bets and bluffs all follow from one calculation, so they never contradict each other. It also carries over to a new variant |
| A weighted list of hands instead of random cards | A player who has bet three times does not hold random cards. Against random cards we would call far too much |
| Learning starts from a typical player, not from zero | Habits need dozens of hands to show. Until then the best guess is the average of a large group. Ours is 60 random rivals and about a million of their decisions |
| The picture gets sharper with evidence | Each player has a fairly clear cut-off ("I raise the best fifth"), but we don't know where it is at first. So early predictions are vague, and later ones precise |
| Learning is limited | A clever opponent may fold on purpose until we bluff too much. So a few hands change little, old evidence fades, no estimate leaves fixed limits, and nobody is ever expected to fold their best hands |
| We ask which hands a player still has when they act | Someone who bets a third of the time does not bet the best third of all hands. They have folded their weak hands before, so it is the best third of what is left, which is stronger. Ignoring this made us call too much (found in the second rehearsal) |
| We learn how often they bet their very best hands | Some players always do, others set traps. Showdowns tell |
| A theory for balanced players | A strong bot has no habits to exploit. Treating it as a weak one makes us bluff into hands that call |
| No theory for players who act at random | We built and tested one. It helped only against bots we already beat, and lost to our own previous version, because a strong player's bluffs look random too |
| A bet's size is judged against that player's usual size | Players differ far more from each other than from one bet to the next. Someone who always bets big tells us nothing by betting big |
| The solver does not play the hands itself | Its simplified game knows how strong a hand is, but not which cards it holds. Playing it directly lost to our own bots. Its estimate of what later betting is worth made our main strategy better |
| Four bet sizes (0.4, 0.75, 1.25 and 2 times the pot) plus all-in when little is left | Three sizes did as well, five did worse, probably because with more options the bot more often picks one it has overestimated |
| Fold out a safe lead: built, but **off** | It only makes sense if matches count and chips don't. Switch: `ranking_by_wins`, see the README |

## If hands change: Anaconda Hold'em, last year's finals

The betting works exactly as above. Two things are different, and both live in `variants/anaconda.py`.

**What we know about their hand.** No new cards appear after the deal. After the first exchange we know ten of the fourteen cards in play: our original seven, three of which are now in their hand, and the three they gave us. Only four of their cards are hidden. We draw several hundred samples of those four. Each one counts by how likely someone with that hand would have passed what we really received, and would have bet as they did.

**Which cards to give away.**
- *First exchange:* from a table that says what every set of four cards is worth. We computed it by letting two copies of the bot pass cards against each other, in rounds of 100,000 deals.
- *Second and third exchange:* we look ahead. For every choice, both sides play on against each hand they may hold, and we keep the choice that wins most often. That added 3.6 points (2.4 to 4.8) to the share of showdowns won.

| Choice | Reason |
|---|---|
| Looking ahead only from the second exchange on | Before the first one, all seven of their cards are hidden, and looking ahead gained nothing measurable |
| We expect our own gifts to come back | Of the two cards that come in the second exchange, 1.5 are ones we gave. So a gift is mostly a loan |
| We never raise in the extra turn the engine gives the small blind | The written rules don't mention that turn. We check until the organisers say it is intended |

## If a card is thrown onto the board: Toss, MIT's 2026 game

Everyone gets three cards. After a flop of two cards, the big blind throws one of theirs onto the board, face up. Then the small blind does the same. All of this is in `variants/toss.py`.

- **A thrown card still counts for its owner**, because it lies on the board. So throwing never costs us anything. All that matters is how much the card helps the opponent.
- **Which card?** We try all three against the hands they may hold, on the same random turns and rivers, and keep the choice that wins most often. On 6,000 identical deals this won 6.5 points more showdowns than a random card and 1.2 points (0.9 to 1.5) more than a simple table.
- **What their throw tells us:** they probably kept more useful cards than the one they threw. Each hand they may hold counts by how likely someone would throw that card from it.
- **Small pairs are good here.** Opponents throw low cards, which turn small pairs into three of a kind. 2-2-3 beats a random hand 54% of the time. So the strength of starting hands was measured in the real game, not taken from Hold'em.

## The solver, for the technically curious

- **Method:** counterfactual regret minimisation (CFR+). The solver plays the game against itself, and after each round of play it moves towards the actions it regrets not having taken. The average of all its strategies approaches one that nobody can exploit within the simplified game.
- **Simplified game:** a hand is reduced to its place among all hands, in 20 steps. New cards move it up or down with probabilities measured by dealing 2,000 boards. Blinds, stacks, order of play and betting rounds are the real ones, with one to three bet sizes.
- **Check:** on Kuhn and Leduc poker, two small games with published answers, it gives the known values.
- **Time:** under two minutes on 4 cores for Sneak Peek and Toss, 12 seconds for Anaconda, so it can be repeated for a new variant on launch day.
