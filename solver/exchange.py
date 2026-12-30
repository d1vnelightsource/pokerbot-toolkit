"""Anaconda's three exchanges, solved offline by playing them against ourselves.

What is it worth to keep these 5 cards, if two more cards come and one more exchange follows?
And these 4? Working backwards from the showdown gives a value for every set of cards. The values
depend on which cards opponents give away, and that depends on the values, so we repeat: play
200,000 deals with the current values, see what gets passed and what wins, and compute again.

Betting is left out here. A value is the chance to win against a typical opponent's hand.
"""
import itertools
from math import comb

import numpy as np

from toolkit.cardsets import cards_of, masks, number, patterns, spread
from toolkit.evaluator import evaluate

CHOICES = {give: list(itertools.combinations(range(7), 7 - give)) for give in (3, 2, 1)}     # positions kept


class Exchange:
    """The values, and everything needed to improve them."""

    def __init__(self, seed=0, deals=100_000):
        self.rng, self.deals = np.random.default_rng(seed), deals
        self.five, self.four = patterns(5), patterns(4)
        some = np.sort(self._deal(self.deals)[:, :7], axis=1)
        self.scale = np.quantile(evaluate(masks(some)), np.linspace(0, 1, 401)[1:-1])   # what a hand must beat
        # What opponents give us, as card sets. To begin with: any cards.
        self.given = {n: masks(some[:, :n]) for n in (3, 2, 1)}
        self.keep5, self.keep4 = None, None
        self.help3 = np.zeros(comb(52, 3), dtype=np.float32)    # what our gifts are worth to the opponent
        self.help2 = np.zeros(comb(52, 2), dtype=np.float32)
        self.help1 = np.zeros(52, dtype=np.float32)

    def _deal(self, n):
        return self.rng.random((n, 52)).argpartition(14, axis=1)[:, :14]

    def wins(self, scores):
        """Chance that a final hand with this score wins."""
        return (np.searchsorted(self.scale, scores, "left") + np.searchsorted(self.scale, scores, "right")) / (2 * len(self.scale))

    def _last(self, six, tries=16):
        """Value of keeping these six cards: one more card comes. `six`: card sets of any shape."""
        came = self.rng.choice(self.given[1], tries)
        fits = (six[..., None] & came) == 0
        return (self.wins(evaluate(six[..., None] | came)) * fits).sum(axis=-1) / np.maximum(fits.sum(axis=-1), 1)

    def before_single(self, hands, tries=16):
        """For seven-card hands (sets): the values of giving away each card, [..., 7], cards ascending."""
        bits = np.int64(1) << cards_of(hands, 7)
        return self._last(hands[..., None] ^ bits, tries), bits

    def improve(self, part=slice(None), pairs=48, tries=12):
        """New values for five-card sets, for a part of all patterns (so that several processes share the work)."""
        out = []
        for chunk in np.array_split(self.five[part], max(1, len(self.five[part]) // 400)):
            came = self.rng.choice(self.given[2], pairs)
            fits = (chunk[:, None] & came) == 0
            hands = np.where(fits, chunk[:, None] | came, chunk[:, None])
            best = np.zeros(hands.shape)
            at = np.nonzero(fits)
            values, _ = self.before_single(hands[at], tries)
            best[at] = values.max(axis=1)
            out.append(best.sum(axis=1) / np.maximum(fits.sum(axis=1), 1))
        return np.concatenate(out)

    def set_five(self, values):
        self.five_values = values
        self.keep5 = spread(values, 5)
        came, out = self.given[3], []
        for chunk in np.array_split(self.four, 64):
            some = self.rng.choice(came, 160)
            fits = (chunk[:, None] & some) == 0
            hands = (chunk[:, None] | some)[fits]
            best = np.zeros(fits.shape)
            best[fits] = self.double(cards_of(hands, 7))[0].max(axis=1)
            out.append(best.sum(axis=1) / fits.sum(axis=1))
        self.four_values = np.concatenate(out)
        self.keep4 = spread(self.four_values, 4)

    # --- choices: values of every way to split [hand, choice], for hands as sorted card indices ------------
    def triple(self, cards):
        keep, give = np.array(CHOICES[3]), np.array([[i for i in range(7) if i not in c] for c in CHOICES[3]])
        return self.keep4[number(cards[:, keep])] - self.help3[number(cards[:, give])], keep, give

    def double(self, cards):
        keep, give = np.array(CHOICES[2]), np.array([[i for i in range(7) if i not in c] for c in CHOICES[2]])
        return self.keep5[number(cards[:, keep])] - self.help2[number(cards[:, give])], keep, give

    def single(self, cards):
        values, _ = self.before_single(masks(cards))
        keep = np.array([[i for i in range(7) if i != c] for c in range(7)])
        return values - self.help1[cards], keep, np.arange(7)[:, None]

    def play(self, other=None, deals=None):
        """Self-play (or against `other`): both hands before each round of betting and at the end."""
        players, dealt = (self, other or self), self._deal(deals or self.deals)
        hands = [np.sort(dealt[:, :7], axis=1), np.sort(dealt[:, 7:], axis=1)]
        story = {"kept": [], "gave": [], "hands": [], "worth": []}
        rows = np.arange(len(dealt))[:, None]
        for step in ("triple", "double", "single"):
            kept, gave, worth = [], [], []
            for player, cards in zip(players, hands):
                values, keep, give = getattr(player, step)(cards)
                best = values.argmax(axis=1)
                kept.append(cards[rows, keep[best]])
                gave.append(cards[rows, give[best]])
                worth.append(values[rows[:, 0], best])
            hands = [np.sort(np.concatenate([kept[i], gave[1 - i]], axis=1), axis=1) for i in (0, 1)]
            for key, value in zip(story, (kept, gave, hands, worth)):
                story[key].append(value)
        story["scores"] = [evaluate(masks(h)) for h in hands]
        return story

    def learn(self, story):
        """From self-play: what gets passed, what wins, and how much each gift helps the opponent."""
        both = lambda key, step: np.concatenate(story[key][step])
        self.scale = np.quantile(np.concatenate(story["scores"]), np.linspace(0, 1, 401)[1:-1])
        self.given = {n: masks(both("gave", 3 - n)) for n in (3, 2, 1)}
        self.kept = {n: masks(both("kept", n - 4)) for n in (4, 5, 6)}

    def gifts(self):
        """The value of our gifts to an opponent who keeps what opponents usually keep."""
        def average(count, kept, worth, tries):
            examples = patterns(count)
            some, out = self.rng.choice(kept, tries), []
            for gift in examples:
                fits = some[(some & gift) == 0] | gift
                out.append(worth(fits).mean())
            out = np.array(out)
            return spread(out - np.average(out), count)
        self.help3 = average(3, self.kept[4], lambda h: self.double(cards_of(h, 7))[0].max(axis=1), 300)
        self.help2 = average(2, self.kept[5], lambda h: self.before_single(h)[0].max(axis=1), 400)
        self.help1 = average(1, self.kept[6], lambda h: self.wins(evaluate(h)), 4000)


def match(a, b, deals=100_000):
    """How often does the first player's final hand win, with 95% interval? Betting is left out."""
    x, y = a.play(b, deals)["scores"]
    won = (x > y) + 0.5 * (x == y)
    return won.mean(), 1.96 * won.std() / len(won) ** 0.5


def measure_moves(steps, deals, seed):
    """How hands move between strength steps from one betting round to the next when both players
    pass by the stored tables: one matrix of counts per gap, as solver/ladder.py wants them."""
    from variants.anaconda import ExchangeTables, merged
    tables, rng = ExchangeTables(), np.random.default_rng(seed)
    dealt = rng.random((deals, 52)).argpartition(14, axis=1)[:, :14]
    hands, before, counts = [np.sort(dealt[:, :7], axis=1), np.sort(dealt[:, 7:], axis=1)], None, []
    for done, give in enumerate((3, 2, 1), 1):
        (a, x), (b, y) = (tables.split(h, give) for h in hands)
        hands = [merged(a, y), merged(b, x)]
        now = np.minimum((tables.place(np.concatenate(hands), done) * steps).astype(int), steps - 1)
        if before is not None:
            counts.append(np.zeros((steps, steps)))
            np.add.at(counts[-1], (before, now), 1.0)
        before = now
    return counts
