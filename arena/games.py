"""Every game the arena can play. A new game needs one entry here and a module in variants/."""
import importlib
import os
import pathlib
from dataclasses import dataclass

from toolkit.config import LIMITS

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFERENCE = pathlib.Path(os.environ.get("POKERBOT_REFERENCE", ROOT / "reference" / "iit-pokerbots-2026"))


@dataclass(frozen=True)
class Game:
    folder: pathlib.Path    # the organisers' files: engine.py, and bots/pkbot
    variant: str            # our module:Class with the rules and special phases
    upload: pathlib.Path    # the file to submit

    def rules(self):
        """Our description of the game, ready for use."""
        module, name = self.variant.split(":")
        return getattr(importlib.import_module(module), name)(LIMITS)


GAMES = {
    "prelims": Game(REFERENCE / "prelims", "variants.sneak_peek:SneakPeek", ROOT / "submit" / "bot.py"),
    # The 2026 finals engine twice: once for the safety tests of Stage 1, which don't play well on
    # purpose, and once as a real game.
    "finals": Game(REFERENCE / "finals", "tests.finals_variant:FinalsRules", ROOT / "submit" / "finals_unused.py"),
    "anaconda": Game(REFERENCE / "finals", "variants.anaconda:Anaconda", ROOT / "submit" / "anaconda.py"),
    # Games to practise on, made from the prelims engine by tools/practice_game.py. Four private cards each,
    # exactly two of which must be used:
    "omaha": Game(ROOT / "build" / "games" / "omaha", "variants.omaha:SneakPeekOmaha", ROOT / "build" / "omaha_bot.py"),
    # The game of MIT Pokerbots 2026: three private cards each, one of which is thrown onto the board:
    "toss": Game(ROOT / "build" / "games" / "toss", "variants.toss:Toss", ROOT / "submit" / "toss.py"),
}
