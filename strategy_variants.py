"""Experimental agents. Run python strategy_variants.py to reproduce the comparisons."""
from fractions import Fraction
from functools import lru_cache
from itertools import product

from rmodal import And, Box, Imp, Not, Or, RCtx, Var, rplay
from run import G, rand_game
from v5 import exact_fair_point
from v8 import V8


@lru_cache(maxsize=512)
def chicken_actions(game, role):
    """Identify Straight for us and for them, permitting independent relabellings."""
    if game.n(0) != 2 or game.n(1) != 2:
        return None
    for a, b in product((0, 1), repeat=2):
        if all(game.u(i, h, 1 - k) > game.u(i, 1 - h, 1 - k) >
               game.u(i, 1 - h, k) > game.u(i, h, k)
               for i, h, k in ((role, a, b), (1 - role, b, a))):
            return a, b
    return None


class DelayedDemand(V8):
    """In Chicken, condition a mixed demand on proving that the opponent always yields."""
    def __init__(self, name="DelayedDemand", depth=12, probability=Fraction(3, 10)):
        super().__init__(name)
        self.depth, self.probability = depth, Fraction(str(probability))

    def build(self, g, role, me, opp, ctx):
        spec = super().build(g, role, me, opp, ctx)
        actions = chicken_actions(g, role)
        if actions is not None:
            hard, their_hard = actions
            ticks = self.probability * ctx.rnd.m
            if self.depth < 0 or not 0 <= ticks <= ctx.rnd.m or ticks.denominator != 1:
                raise ValueError("use a nonnegative depth and a probability on the private grid")
            spec["demand"] = Box(ctx.plays(opp, lambda p: 1 - their_hard), self.depth), hard, ticks
        return spec

    def program(self, g, role, me, opp, r, ctx):
        rules, default = super().program(g, role, me, opp, r, ctx)
        demand = self._cache[me, opp].get("demand")
        if demand is not None:
            proof, hard, ticks = demand
            rules.insert(0, (proof, hard if r[2] < ticks else 1 - hard))
        return rules, default


def once(formula):
    """The formula held on at least one strictly earlier level."""
    return Not(Box(Not(formula)))


class WithdrawalAware(V8):
    """Renew Chicken's fair offer when a private demand diverges against a Straight stone."""
    def __init__(self, name="WithdrawalAware", **options):
        super().__init__(name, **options)

    def build(self, g, role, me, opp, ctx):
        spec = super().build(g, role, me, opp, ctx)
        actions = chicken_actions(g, role)
        if actions is None:
            return spec
        hard, their_hard = actions
        probe = (opp[0], self.const(hard), 1 - role)
        equal = []
        for actual, counterfactual in zip(ctx.keys(opp), ctx.keys(probe)):
            x, y = Var(actual, their_hard), Var(counterfactual, their_hard)
            equal.extend((Imp(x, y), Imp(y, x)))
        same = And(*equal)
        public_policy = And(*(Or(*(And(*(Var(key, a) for key in ctx.keys(opp, p)))
                                   for a in (0, 1))) for p in range(ctx.rnd.npub)))
        # This event stays true after the first divergence following a shared mix.
        shared_mix = once(And(same, Not(public_policy)))
        withdrew = once(And(shared_mix, Not(same)))
        fp = self.fairpoint(g, ctx)
        # Allow the other player time to respond to the new offer. At the limit,
        # continued acceptance entails its complete fair policy on every draw.
        grace_elapsed = once(once(withdrew))
        offer = And(withdrew, Box(Imp(grace_elapsed, ctx.plays(opp, fp[1 - role]))))
        fair_actions = tuple((fp[role](p),) * ctx.rnd.m for p in range(ctx.rnd.npub))
        spec["packages"].insert(0, (offer, fair_actions))
        return spec


@lru_cache(maxsize=512)
def seat_deal(g, npub):
    """Best total seat-normalised payoff above the published deal, assuming equiprobable seats."""
    fair = exact_fair_point(g, npub)[2]
    spans = [max(v[i] for v in g.U.values()) - min(v[i] for v in g.U.values()) or 1 for i in (0, 1)]

    def gain(cell):
        return sum((Fraction(str(v)) - Fraction(str(f))) / s
                   for v, f, s in zip(g.U[cell], fair, spans)) / 2

    best = max(g.U, key=gain)
    return best, gain(best)


class SeatLottery(V8):
    """Exact copies opt into a deal evaluated before either learns its seat."""
    def __init__(self, name="SeatLottery"):
        super().__init__(name)

    def program(self, g, role, me, opp, r, ctx):
        if type(self) is type(opp[0]) is SeatLottery:
            cell, gain = seat_deal(g, ctx.rnd.npub)
            if gain > 0:
                return [], cell[role]
        return super().program(g, role, me, opp, r, ctx)


@lru_cache(maxsize=512)
def binary_security(g, role, slots):
    """Highest guaranteed payoff attainable with two actions and this private grid."""
    def guaranteed(k):
        return min((k * Fraction(str(g.u(role, 0, b))) + (slots - k) * Fraction(str(g.u(role, 1, b)))) / slots
                   for b in range(g.n(1 - role)))
    return max((guaranteed(k), k) for k in range(slots + 1))


class SecurityFloor(V8):
    """Take a private guarantee whenever the proposed fair payoff is strictly lower."""
    def __init__(self, name="SecurityFloor"):
        super().__init__(name)

    def program(self, g, role, me, opp, r, ctx):
        if g.n(role) == 2:
            guarantee, ticks = binary_security(g, role, ctx.rnd.m)
            if guarantee > Fraction(str(self.fairpoint(g, ctx)[2][role])):
                return [], int(r[2] >= ticks)
        return super().program(g, role, me, opp, r, ctx)



def published_games():
    from tournament import NAMED
    return NAMED + [rand_game(f"r{n}-{s}", n, s) for n, count in ((2, 40), (3, 20))
                    for s in range(1000, 1000 + count)]


def field_game(g):
    """Replace V8 as the 21st entrant. Only Chicken-shaped games use the new rule."""
    from tournament import AGENTS, RND
    totals = [0.0, 0.0, 0.0]
    changes = [0, 0]
    chicken = chicken_actions(g, 0) is not None
    for name, factory in AGENTS.items():
        for role in (0, 1):
            def match(cls):
                other = cls() if name == "V8" else factory()
                agents = (cls(), other) if role == 0 else (other, cls())
                return rplay(g, *agents, RCtx(g, RND), N=60)[-1]

            base = match(V8)
            withdrawal = match(WithdrawalAware) if chicken else base
            seat = match(SeatLottery)
            changes[0] += withdrawal != base
            changes[1] += seat != base
            values = [pay[role] for pay in g.U.values()]
            span = max(values) - min(values) or 1
            for i, score in enumerate((base, withdrawal, seat)):
                totals[i] += (score[role] - min(values)) / span
    return [v / (2 * len(AGENTS)) for v in totals], changes


def compare_field():
    from concurrent.futures import ProcessPoolExecutor
    from statistics import mean
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(field_game, published_games()))
    print("72-game scores (V8, WithdrawalAware, SeatLottery)",
          [mean(row[0][i] for row in rows) for i in range(3)],
          "changed ordered comparisons vs V8", [sum(row[1][i] for row in rows) for i in (0, 1)])


def compare():
    from tournament import NAMED, RND

    def play(g, x, y):
        return rplay(g, x, y, RCtx(g, RND), N=96)[-1]

    chicken = NAMED[5]
    tuned = G("Chicken-166", chicken.acts, [[(0, 0), (-65, 166)], [(166, -65), (-6500, -6500)]])
    for g in (chicken, tuned):
        for d in (3, 8, 12, 16, 24, 30):
            print(g.name, d, "V8 then demander", play(g, V8(), DelayedDemand(depth=d)),
                  "WithdrawalAware then demander", play(g, WithdrawalAware(), DelayedDemand(depth=d)))
        print(g.name, "demander copies", play(g, DelayedDemand(), DelayedDemand()))

    for q in (Fraction(3, 10), Fraction(4, 10)):
        missed = []
        for depth in range(33):
            def demand():
                return DelayedDemand(depth=depth, probability=q)
            ev = play(chicken, WithdrawalAware(), demand())
            assert ev == play(chicken, demand(), WithdrawalAware())[::-1]
            if ev != (2, 2):
                missed.append(depth)
        print("Chicken demand", q, "depths missing fair play in 0..32", missed)

    games = published_games()
    gains = []
    for g in games:
        cross = play(g, SeatLottery(), V8()), play(g, V8(), SeatLottery())
        fair = play(g, V8(), V8())
        assert cross == (fair, fair), g.name
        cell, gain = seat_deal(g, RND.npub)
        assert play(g, SeatLottery(), SeatLottery()) == (g.U[cell] if gain else fair), g.name
        gains.append(gain)
    print("SeatLottery: strict improvements", sum(v > 0 for v in gains), "of", len(games),
          "mean normalised self-play gain", float(sum(gains) / len(gains)))

    zero_sum = G("BiasedPennies", (["A", "B"], ["H", "T"]),
                 [[(v, -v) for v in row] for row in ((3, -1), (-1, 1))])
    for x, y in product((V8, SecurityFloor), repeat=2):
        print("Biased pennies", x.__name__, y.__name__, play(zero_sum, x(), y()))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--field", action="store_true", help="also compare with the 21-agent field")
    args = parser.parse_args()
    compare()
    if args.field:
        compare_field()
