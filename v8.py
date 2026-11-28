"""V8: share a small fraction of a payoff shortfall with the opponent.

Relative to the agreed ex-ante fair point, measure each player's gain in units
of that seat's payoff range. For own gain u and opponent gain v, require
v <= 0 and v <= rate*u. The intersection of two half-planes is convex, so
certificates for conditional policies also hold after averaging. A certified
fair public lottery may instead meet the condition as one complete deal.

If the grid makes the caps infeasible, first minimize the excess above the
old fair cap, then the excess above the shortfall cap. The fixed experimental
field uses exhaustive default search. Large default grids use local search.
"""
from fractions import Fraction
from functools import lru_cache
from itertools import combinations_with_replacement
from math import comb, lcm

from rmodal import And, Bot, Box, Not, Or, Var
from v7 import V7


@lru_cache(maxsize=512)
def gains(game, role, fair):
    """Integer-scaled, range-normalised gains. Use one common scale for both seats."""
    axes = []
    for seat in (role, 1 - role):
        values = [Fraction(str(pair[seat])) for pair in game.U.values()]
        span = max(values) - min(values) or 1
        target = Fraction(str(fair[seat]))
        rows = []
        for a in range(game.n(role)):
            payoffs = (game.U[a, b] if role == 0 else game.U[b, a]
                       for b in range(game.n(1 - role)))
            rows.append(tuple((Fraction(str(pair[seat])) - target) / span for pair in payoffs))
        axes.append(rows)
    scale = lcm(*(x.denominator for axis in axes for row in axis for x in row))
    return tuple(tuple(tuple(int(x * scale) for x in row) for row in axis) for axis in axes)


def excess(u, v, rate):
    return max(0, v), max(0, rate.denominator * v - rate.numerator * u)


@lru_cache(maxsize=32768)
def best_pair(own, other, slots, preferred, rate):
    """Best pure/two-action reply, expressed as (first, second, first-action count)."""
    def rank(u, v, preferred_count):
        old, short = excess(u, v, rate)
        return -old, -short, u, preferred_count

    size = len(own)
    best = max(range(size), key=lambda a: rank(own[a], other[a], a == preferred))
    result = best, best, slots
    key = rank(slots * own[best], slots * other[best], slots * (best == preferred))
    if key[:2] == (0, 0) and own[best] == max(own) and (best == preferred or own[preferred] < own[best]):
        return result
    bounds = (other, tuple(rate.denominator * v - rate.numerator * u for u, v in zip(own, other)))
    for a in range(size):
        for b in range(a + 1, size):
            # The lexicographic objective is affine between its two clipping
            # points. On an integer grid it suffices to test their neighbours.
            candidates = {1, slots - 1}
            for values in bounds:
                change = values[a] - values[b]
                if change:
                    floor = (-slots * values[b]) // change
                    candidates.update((floor, floor + 1))
            for k in sorted(k for k in candidates if 0 < k < slots):
                u = k * own[a] + (slots - k) * own[b]
                v = k * other[a] + (slots - k) * other[b]
                weight = k * (a == preferred) + (slots - k) * (b == preferred)
                candidate = rank(u, v, weight)
                if candidate > key:
                    key, result = candidate, (a, b, k)
    return result


@lru_cache(maxsize=8192)
def default_policy(axes, slots, my_fair, their_fair, rate):
    own, other = axes
    n = len(own)
    def rank(counts):
        us = [sum(k * x for k, x in zip(counts, column)) for column in zip(*own)]
        vs = [sum(k * x for k, x in zip(counts, column)) for column in zip(*other)]
        violations = [excess(u, v, rate) for u, v in zip(us, vs)]
        return (-max(t[0] for t in violations), -max(t[1] for t in violations),
                min(us), us[their_fair], sum(us), -sum(vs), counts[my_fair])

    if comb(slots + n - 1, n - 1) <= 20000:
        # Positions of the n-1 dividers in a weak composition of slots.
        def counts(breaks):
            ends = (0, *breaks, slots)
            return tuple(y - x for x, y in zip(ends, ends[1:]))
        return max((counts(bs) for bs in combinations_with_replacement(range(slots + 1), n - 1)),
                   key=rank)

    pure = [tuple(slots * (i == a) for i in range(n)) for a in range(n)]
    even = tuple(slots // n + (i < slots % n) for i in range(n))
    current = max([even, *pure], key=rank)
    score = rank(current)
    while True:
        next_counts, next_score = current, score
        for a, count in enumerate(current):
            if not count:
                continue
            for b in range(n):
                if a == b:
                    continue
                trial = list(current)
                trial[a] -= 1
                trial[b] += 1
                candidate = rank(trial)
                if candidate > next_score:
                    next_counts, next_score = tuple(trial), candidate
        if next_score == score:
            return current
        current, score = next_counts, next_score


class V8(V7):
    def __init__(self, name="V8", rate=Fraction(1, 100), read_steps=None, **kwargs):
        super().__init__(name, **kwargs)
        self.rate = rate
        self.read_steps = read_steps

    def policies(self, nB, rnd):
        """Optionally read a coarser set of thresholds than we can privately play."""
        if self.read_steps is None or rnd.k != 1 or self.read != "threshold":
            return super().policies(nB, rnd)
        steps = int(self.read_steps)
        if steps < 1 or rnd.m % steps:
            raise ValueError("read_steps must be a positive divisor of the private grid")
        pure = [lambda c, f, a=a: a for a in range(nB)]
        mixed = [lambda c, f, a=a, b=b, k=k: a if f < k else b
                 for a in range(nB) for b in range(nB) if a != b
                 for k in range(rnd.m // steps, rnd.m, rnd.m // steps)]
        return pure + mixed

    def parameters(self, g, role, ctx):
        rate = Fraction(str(self.rate))
        if rate <= 0:
            raise ValueError("shortfall rate must be positive")
        fair = self.fairpoint(g, ctx)[2]
        return gains(g, role, fair), rate

    def reply(self, g, role, counts, preferred, slots):
        axes, rate = self.parameters(g, role, self._ctx)
        own, other = (tuple(sum(x * k for x, k in zip(row, counts)) for row in axis)
                      for axis in axes)
        return best_pair(own, other, slots, preferred, rate)

    def respond(self, g, role, q, myF_p, rnd):
        ticks = rnd.m * rnd.k
        counts = tuple(round(v * ticks) for v in q)
        if any(abs(v * ticks - k) > 1e-10 for v, k in zip(q, counts)):
            exact = tuple(Fraction(str(v)) for v in q)
            scale = lcm(*(v.denominator for v in exact))
            counts = tuple(int(v * scale) for v in exact)
        return self.reply(g, role, counts, myF_p, rnd.m)

    def default_mix(self, g, role, myF_p, opF_p, rnd):
        axes, rate = self.parameters(g, role, self._ctx)
        return default_policy(axes, rnd.m, myF_p, opF_p, rate)

    def build(self, g, role, me, opp, ctx):
        spec = super().build(g, role, me, opp, ctx)
        rnd = ctx.rnd
        # Retain the earlier challenger's delayed PD handshake, only when both
        # cooperative actions themselves implement the fair point on every draw.
        fp = self.fairpoint(g, ctx)
        if g.n(role) == g.n(1 - role) == 2:
            a, b = fp[role](0), fp[1 - role](0)
            pure_fair = all((fp[role](p), fp[1 - role](p)) == (a, b) for p in range(rnd.npub))
            dilemma = all(g.u(i, 1 - c, h) > g.u(i, c, h) for i, c in ((role, a), (1 - role, b)) for h in (0, 1))
            benefits = all(g.u(i, c, e) > g.u(i, 1 - c, 1 - e) for i, c, e in ((role, a, b), (1 - role, b, a)))
            if pure_fair and dilemma and benefits:
                probe = (opp[0], self.const(1 - a), 1 - role)
                tried_c = Not(Box(Not(ctx.plays(probe, lambda p: b)), 1))
                tried_d = Not(Box(Not(ctx.plays(probe, lambda p: 1 - b))))
                retry = And(tried_c, tried_d, Box(ctx.plays(opp, lambda p: b), 2))
                spec["L"] = [(retry, a)] + spec["L"]
        packages = []
        spec["packages"] = packages
        if not self.kmax:
            return spec

        # Re-offer the fair deal after a private mix or a change of demand.
        # Start after the initial Löb tier's two vacuous levels. Allow one
        # commitment-search window for the other party to withdraw its demand.
        # Continuing at the fixed point requires their complete fair policy.
        their_fair = fp[1 - role]
        public_policies = []
        for p in range(rnd.npub):
            keys = ctx.keys(opp, p)
            pure_actions = [Box(And(*(Var(key, b) for key in keys))) for b in range(g.n(1 - role))]
            public_policies.append(Or(*pure_actions))
        fixed_public_policy = And(*public_policies)
        accept = And(Not(Box(Bot(), 2)), Not(fixed_public_policy),
                     Box(ctx.plays(opp, their_fair), self.kmax + 2))
        actions = tuple((fp[role](p),) * rnd.m for p in range(rnd.npub))
        packages.append((accept, actions))

        if rnd.npub == 1:
            return spec
        policies = self.policies(g.n(1 - role), rnd)
        size = len(policies)
        # Reuse V7's guarded read at the same proof stratum for every public draw.
        for i, policy in enumerate(policies):
            counts = tuple(sum(policy(c, f) == b for c in range(rnd.k) for f in range(rnd.m))
                           for b in range(g.n(1 - role)))
            slots = rnd.npub * rnd.m
            plan = self.reply(g, role, counts, spec["myF"](0), slots)
            local = [spec["C"][p][i][2:] for p in range(rnd.npub)]
            separate = [0] * g.n(role)
            for a, b, k in local:
                separate[a] += k
                separate[b] += rnd.m - k
            a, b, k = plan
            pooled = [0] * g.n(role)
            pooled[a] += k
            pooled[b] += slots - k
            if pooled == separate:
                continue
            actions = tuple(tuple(a if f * rnd.npub + p < k else b for f in range(rnd.m))
                            for p in range(rnd.npub))
            for level in range(self.kmax):
                index = level * size + i
                proof = And(*(spec["C"][p][index][1] for p in range(rnd.npub)))
                packages.append((proof, actions))

        # Accept a publicly relabelled fair deal when our allocated action is
        # already payoff-maximising on each draw. The whole contract earns F.
        # Cyclic shifts cover every relabelling on the tournament's public coin.
        for shift in range(rnd.npub):
            op = tuple(fp[1 - role]((p + shift) % rnd.npub) for p in range(rnd.npub))
            ours = tuple(fp[role]((p + shift) % rnd.npub) for p in range(rnd.npub))
            if len(set(op)) == 1 or any(g.u(role, a, b) < max(g.u(role, x, b) for x in range(g.n(role)))
                                        for a, b in zip(ours, op)):
                continue
            body = ctx.plays(opp, lambda p: op[p])
            actions = tuple((a,) * rnd.m for a in ours)
            for level in range(1, self.kmax + 1):
                packages.append((And(Not(Box(Bot(), level)), Box(body, level)), actions))
        return spec

    def program(self, g, role, me, opp, r, ctx):
        rules, default = super().program(g, role, me, opp, r, ctx)
        spec = self._cache[me, opp]
        index = len(spec["R"]) + 1 + len(spec["L"])
        p, _, f = r
        rules[index:index] = [(cond, actions[p][f]) for cond, actions in spec["packages"]]
        return rules, default
