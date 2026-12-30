"""Turns duel results into tables a person can read."""


def percent(interval):
    mid, low, high = interval
    return f"{mid:6.1%}  [{low:5.1%}, {high:5.1%}]"


def chips(interval):
    mid, low, high = interval
    return f"{mid:+7.1f}  [{low:+6.1f}, {high:+6.1f}]"


def matchup_table(name, rows):
    """`rows` maps each opponent to a summary from the first bot's point of view."""
    lines = [f"{name} against each opponent (95% intervals)", "",
             f"{'opponent':28s}{'matches':>8s}  {'match win rate':24s}{'chips per hand':26s}"
             f"{'s/match':>8s}{'slowest':>10s}{'fallbacks':>10s}{'problems':>9s}"]
    for opponent, s in sorted(rows.items(), key=lambda kv: kv[1]["win_rate"][0]):
        lines.append(f"{opponent:28s}{s['matches']:8d}  {percent(s['win_rate']):24s}{chips(s['chips_per_hand']):26s}"
                     f"{s['seconds_per_match']:8.2f}{s['slowest_s'] * 1000:7.1f} ms{s['fallback']:10d}"
                     f"{s['problems'] + s['errors'] + s['hard_stops']:9d}")
    worst, w = min(rows.items(), key=lambda kv: (kv[1]["win_rate"][0], kv[1]["chips_per_hand"][0]))
    proven = sum(s["win_rate"][1] > 0.5 for s in rows.values())
    lines += ["", f"Worst matchup: {worst}, {w['win_rate'][0]:.1%} of matches won, "
                  f"{w['chips_per_hand'][0]:+.1f} chips per hand.",
              f"Significantly above 50% against {proven} of {len(rows)} opponents.",
              f"Slowest reply {max(s['slowest_s'] for s in rows.values()) * 1000:.1f} ms, "
              f"longest average match {max(s['seconds_per_match'] for s in rows.values()):.2f} s, "
              f"{sum(s['fallback'] for s in rows.values())} fallbacks."]
    return "\n".join(lines)


def cross_table(names, summaries):
    """Win rate of the row bot against the column bot. `summaries` maps (row, column)."""
    short = [n[:11] for n in names]
    lines = ["Match win rate of each row against each column", "",
             f"{'':14s}" + "".join(f"{s:>12s}" for s in short) + f"{'average':>10s}  worst matchup"]
    average = {a: sum(summaries[a, b]["win_rate"][0] for b in names if b != a) / (len(names) - 1) for a in names}
    for a in sorted(names, key=lambda n: -average[n]):
        cells = "".join(f"{'-':>12s}" if b == a else f"{summaries[a, b]['win_rate'][0]:12.0%}" for b in names)
        worst = min((b for b in names if b != a), key=lambda b: summaries[a, b]["win_rate"][0])
        lines.append(f"{a[:13]:14s}{cells}{average[a]:10.0%}  {worst} ({summaries[a, worst]['win_rate'][0]:.0%})")
    return "\n".join(lines)
