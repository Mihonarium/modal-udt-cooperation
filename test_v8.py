"""Run with python test_v8.py. Uses the modal evaluator and the bounded tower."""
from fractions import Fraction
from itertools import product
from random import Random
from unittest import TestCase, main

from bounded7 import Tower
from rmodal import Box, R, RCtx, RPolicy, expected, rplay
from run import G, rand_game
from tournament import AGENTS, NAMED, RND
from v5 import fair_point
from v7 import V7
from v8 import V8, best_pair, excess


class ChickenDemand(V7):
    """Two previous invaders, reproduced without a source-identity check."""
    def __init__(self, triple):
        super().__init__("mutant")
        self.triple = triple
        self.checks = {}

    def program(self, g, role, me, opp, r, ctx):
        rules, default = super().program(g, role, me, opp, r, ctx)
        if (me, opp) not in self.checks:
            yields = ctx.plays(opp, lambda p: 0)
            depths = (2, 4, 7) if self.triple else (3,)
            self.checks[me, opp] = [Box(yields, k) for k in depths]
        actions = [int(r[2] < 4)]
        if self.triple:
            actions = [1, int(r[2] != 5), *actions]
        return list(zip(self.checks[me, opp], actions)) + rules, default


def play(game, a, b, rnd=RND, depth=40):
    return rplay(game, a, b, RCtx(game, rnd), N=depth)[-1]


class ShortfallTests(TestCase):
    def test_mutants_can_return_to_fair(self):
        game = NAMED[5]
        for triple in (False, True):
            self.assertEqual(play(game, V7(), ChickenDemand(triple)), (-0.4, 2))
            self.assertEqual(play(game, V8(), ChickenDemand(triple)), (2, 2))
            self.assertEqual(play(game, ChickenDemand(triple), V8()), (2, 2))

    def test_committed_mix_and_reversed_public_coin(self):
        game = NAMED[5]
        fixed = RPolicy(lambda p, c, f: int(f < 4), "fixed 40 percent")
        self.assertEqual(play(game, V8(), fixed), (-2.23, -0.13))
        self.assertEqual(play(game, fixed, V8()), (-0.13, -2.23))
        policy = fair_point(game, 2)[1]
        reverse = RPolicy(lambda p, c, f: policy(1 - p), "reversed public coin")
        self.assertEqual(play(game, V8(), reverse), (2, 2))
        self.assertEqual(play(game, V8(), V8()), (2, 2))

    def test_small_fine_grid_penalty(self):
        # Use the severe-Chicken rock opening. Read threshold commitments in
        # tenths, while executing replies on 2*870 equiprobable tickets.
        game = NAMED[5]
        rnd = R(npub=2, k=1, m=870)
        fixed = RPolicy(lambda p, c, f: int(5 * f < 2 * rnd.m), "fixed 40 percent")
        u, v = play(game, V8(rock="always", read_steps=10), fixed, rnd, depth=32)
        self.assertAlmostEqual(u, -0.4 - 36.6 / 1740)
        self.assertAlmostEqual(v, 2 - 42.6 / 1740)
        self.assertGreaterEqual(2 - v, 0.01 * (2 - u))

    def test_infeasible_penalty_and_unreadable_policy(self):
        game = rand_game("r2-1005", 2, 1005)
        fixed = RPolicy(lambda p, c, f: int(f < 5), "fixed half")
        self.assertEqual(play(game, V8(), fixed), (7.5, 6))
        weighted = G("WeightedPennies", (["A","B"], ["H","T"]),
                     [[(x,-x) for x in row] for row in ((2,-1),(-2,1))])
        scrambled = RPolicy(lambda p, c, f: int(f != 5), "interior seed")
        self.assertEqual(play(weighted, scrambled, V8()), (0.08, -0.08))

    def test_original_games_and_cap_feasibility(self):
        games = [*NAMED, *(rand_game(f"r{n}-{seed}", n, seed)
                           for n, count in ((2, 40), (3, 20))
                           for seed in range(1000, 1000 + count))]
        exceptions = set()
        for g in games:
            name = g.name
            agent, ctx = V8(), RCtx(g, RND)
            fp = agent.fairpoint(g, ctx)
            self.assertEqual(play(g, agent, V8()), fp[2], name)
            # Rock/Löb earn us above fair; the fair-return rules certify both
            # policies. Check the remaining commitment and fallback branches.
            for role in (0, 1):
                axes, rate = agent.parameters(g, role, ctx)
                for pair in g.U.values():
                    self.assertFalse(pair[role] > fp[2][role] and pair[1 - role] > fp[2][1 - role])
                for p in range(RND.npub):
                    preferred = fp[role](p)
                    d = agent.default_mix(g, role, preferred, fp[1 - role](p), RND)
                    for b in range(g.n(1 - role)):
                        u, v = [sum(k * row[b] for k, row in zip(d, axis)) for axis in axes]
                        if max(excess(u, v, rate)):
                            exceptions.add(name)
                    for policy in agent.policies(g.n(1 - role), RND):
                        counts = tuple(sum(policy(0, f) == b for f in range(RND.m))
                                       for b in range(g.n(1 - role)))
                        for slots in (RND.m, RND.m * RND.npub):
                            a, b, k = agent.reply(g, role, counts, preferred, slots)
                            u, v = [sum(w * (k * axis[a][j] + (slots - k) * axis[b][j])
                                        for j, w in enumerate(counts)) for axis in axes]
                            if max(excess(u, v, rate)):
                                exceptions.add(name)
        self.assertEqual(exceptions, {"r2-1005"})

    def test_grid_optimizer_against_exhaustive_search(self):
        rng = Random(38)
        for _ in range(180):
            own, other = [tuple(rng.randint(-12, 12) for _ in range(3)) for _ in range(2)]
            slots, preferred = rng.randint(1, 36), rng.randrange(3)
            rate = Fraction(rng.randint(1, 5), rng.randint(2, 100))
            def rank(plan):
                a, b, k = plan
                u = k * own[a] + (slots - k) * own[b]
                v = k * other[a] + (slots - k) * other[b]
                old, short = excess(u, v, rate)
                return -old, -short, u, k * (a == preferred) + (slots - k) * (b == preferred)
            exhaustive = max(rank(plan) for plan in product(range(3), range(3), range(slots + 1)))
            self.assertEqual(rank(best_pair(own, other, slots, preferred, rate)), exhaustive)

    def test_bounded_entry_point_and_pd_retry(self):
        g = NAMED[5]
        tower = Tower(g, AGENTS["V8"](), ChickenDemand(True), RND)
        trace, _ = rplay(g, V8(), ChickenDemand(True), RCtx(g, RND), N=40, trace=True)
        for d in (0, 2, 4, 6, 8, 9, 12):
            self.assertEqual((tower.policy(0, d), tower.policy(1, d)), trace[d])
        self.assertEqual(expected(g, *trace[-1], RND), (2, 2))
        self.assertEqual(play(NAMED[0], V8(), AGENTS["GreedyUDT"]()), (3, 3))


if __name__ == "__main__":
    main()
