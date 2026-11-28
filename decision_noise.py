"""Known independent execution errors. Modal formulas still describe intentions."""
from fractions import Fraction

from modal import Game


def noise_probability(value):
    try:
        rate = Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("noise must be a probability between 0 and 1") from exc
    if not 0 <= rate <= 1:
        raise ValueError("noise must be a probability between 0 and 1")
    return rate


def with_decision_noise(game, noise=0):
    """Expected utilities for intended actions, in the original payoff units.

    Each player independently executes a uniformly random *different* action
    with the supplied probability. A singleton action set always executes its
    sole action. Zero returns the original game.
    """
    rate = noise_probability(noise)
    if not rate:
        return game

    def channel(n):
        if n == 1:
            return [[1]]
        return [[1 - rate if x == a else rate / (n - 1) for x in range(n)] for a in range(n)]

    row, col = (channel(game.n(i)) for i in (0, 1))
    table = {(a, b): tuple(sum(row[a][x] * col[b][y] * Fraction(str(pair[i]))
                                for (x, y), pair in game.U.items()) for i in (0, 1))
             for a, b in game.U}
    return Game(f"{game.name}@noise={rate}", game.acts, table)
