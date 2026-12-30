"""Every bot the arena knows, and the rule that keeps the held-out ones held out."""
import pathlib

from arena.games import GAMES, ROOT
from tools.bundle import bundle

POOL = {
    "random": "bots.random_legal:RandomLegal",
    "caller": "bots.check_call:CheckCall",
    "template": "bots.styles:Template",
    "maniac": "bots.styles:Maniac",
    "tight": "bots.styles:Tight",
    "bluff_heavy": "bots.styles:BluffHeavy",
    "adaptive": "bots.styles:Adaptive",
    "deceiver": "bots.styles:Deceiver",
    "pot_odds": "bots.pot_odds:PotOdds",
    "regulars": "bots.regulars:Regular",        # a new random personality in every match
}
HELD_OUT = {
    "strangers": "bots.held_out:Stranger",      # likewise, from another population
    "trapper": "bots.held_out:Trapper",
    "over_bettor": "bots.held_out:OverBettor",
    "switcher": "bots.held_out:Switcher",
    "small_ball": "bots.held_out:SmallBall",
    "exploiter": "bots.held_out:Exploiter",
}
VERSIONS = ROOT / "bots" / "versions"       # every accepted submission, frozen
FROZEN = ROOT / "bots" / "frozen"           # opponents as fixed files, see tools/freeze.py


class HeldOutError(Exception):
    pass


def past_versions(stage):
    return {p.stem: p for p in sorted(VERSIONS.glob("v*.py")) if p.stem.split("_")[1] == stage}


def opponent(stage, name, strategy):
    """A pool or held-out bot: its frozen file if there is one, otherwise built from source.

    Opponents use our toolkit, so without freezing them every improvement to the toolkit
    would also change the opponents, and results from different days could not be compared.
    """
    frozen = FROZEN / f"{stage}_{name}.py"
    return frozen if frozen.exists() else build(stage, strategy, name)


def build(stage, strategy, name):
    """Bundle a strategy into the single file the arena plays. Returns its path."""
    path = ROOT / "build" / "arena" / f"{stage}_{name}.py"
    text = bundle(GAMES[stage].variant, strategy)
    if not path.exists() or path.read_text() != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return path


def file_for(stage, name, gate=False):
    """The file for a named bot, a `module:Class`, or a path to a bundled bot."""
    file_name = pathlib.Path(name).stem.removeprefix(f"{stage}_")
    if name in HELD_OUT or name.startswith("bots.held_out") or file_name in HELD_OUT:
        if not gate:
            raise HeldOutError(f"'{name}' is held out. Only tools/gate.py may play it, or it stops "
                               "protecting us from overfitting.")
        return opponent(stage, name, HELD_OUT[name])
    if name in POOL:
        return opponent(stage, name, POOL[name])
    versions = past_versions(stage)
    if name in versions:
        return versions[name]
    if ":" in name:
        return build(stage, name, name.replace(":", "_").replace(".", "_"))
    if pathlib.Path(name).exists():
        return pathlib.Path(name)
    raise SystemExit(f"unknown bot '{name}'. Known: {', '.join([*POOL, *versions])}")
