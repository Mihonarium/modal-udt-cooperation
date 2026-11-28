"""Regression tests for public execution noise and the three strategy comparisons."""
from fractions import Fraction
from unittest import TestCase, main

from bounded7 import Tower, run as bounded_match
from decision_noise import noise_probability, with_decision_noise
from rmodal import RConst, RCtx, RPolicy, rplay
from run import G, rand_game
from strategy_variants import DelayedDemand, SeatLottery, SecurityFloor, WithdrawalAware, seat_deal
from tournament import NAMED, RND
from v5 import fair_point
from v8 import V8


def play(g, x, y):
    return rplay(g, x, y, RCtx(g, RND), N=80)[-1]


class NoiseTests(TestCase):
    def test_input_and_endpoints(self):
        g = NAMED[0]
        self.assertIs(with_decision_noise(g, 0), g)
        self.assertEqual(noise_probability(0.01), noise_probability("1/100"))
        for bad in ("garbage", "1/0", -0.1, 1.1):
            with self.assertRaises(ValueError):
                with_decision_noise(g, bad)
        self.assertEqual(with_decision_noise(g, 1).U[0, 1], g.U[1, 0])
        half = with_decision_noise(g, "1/2")
        self.assertEqual(set(half.U.values()), {(Fraction(9, 4), Fraction(9, 4))})

    def test_rectangular_channel_and_single_action(self):
        g = G("one by three", (["a"], ["x", "y", "z"]), [[(0, 6), (3, 3), (9, 0)]])
        self.assertEqual(with_decision_noise(g, "1/3").U[0, 0], (2, Fraction(9, 2)))

    def test_intentions_and_fair_point_use_noisy_payoffs(self):
        g = with_decision_noise(NAMED[5], "0.01")
        self.assertEqual(fair_point(g, 2)[2], (Fraction(1213, 1250),) * 2)
        self.assertEqual(play(g, V8(), V8()), (0.9704, 0.9704))
        self.assertEqual(play(g, RConst(0), RConst(0)), (0.0296, 0.0296))
        self.assertEqual(bounded_match(NAMED[5], "V8", "V8", 15, 15, RND, noise="1/100")[-1],
                         (0.9704, 0.9704))
        tie = with_decision_noise(NAMED[5], "1/52")
        fair = fair_point(tie, 2)
        self.assertEqual(fair[2], (Fraction(1, 26),) * 2)
        self.assertEqual([fair[i](p) for i in (0, 1) for p in (0, 1)], [0, 0, 0, 0])


class StrategyTests(TestCase):
    def test_withdrawal_and_unconditional_commitment(self):
        g = NAMED[5]
        self.assertEqual(play(g, V8(), DelayedDemand()), (-0.3, 1.5))
        self.assertEqual(play(g, WithdrawalAware(), DelayedDemand()), (2, 2))
        self.assertEqual(play(g, DelayedDemand(), WithdrawalAware()), (2, 2))
        self.assertEqual(play(g, WithdrawalAware(), DelayedDemand(depth=8)), (-0.64, -0.64))
        self.assertEqual(play(g, DelayedDemand(), DelayedDemand()), (2, 2))
        fixed = RPolicy(lambda p, c, f: int(f < 3), "fixed")
        self.assertEqual(play(g, WithdrawalAware(), fixed), (-0.3, 1.5))
        seq, _ = rplay(g, WithdrawalAware(), DelayedDemand(), RCtx(g, RND), N=48, trace=True)
        tower = Tower(g, WithdrawalAware(), DelayedDemand(), RND)
        for d in range(20):
            self.assertEqual(seq[d], (tower.policy(0, d), tower.policy(1, d)))

    def test_role_contract_and_security_floor(self):
        g = rand_game("r2-1022", 2, 1022)
        self.assertEqual(seat_deal(g, 2), ((0, 1), Fraction(27, 80)))
        self.assertEqual(play(g, SeatLottery(), V8()), (2, 6))
        self.assertEqual(play(g, V8(), SeatLottery()), (2, 6))
        self.assertEqual(play(g, SeatLottery(), SeatLottery()), (9, 5))
        biased = G("BiasedPennies", (["A", "B"], ["H", "T"]),
                   [[(u, -u) for u in row] for row in ((3, -1), (-1, 1))])
        self.assertEqual(play(biased, V8(), V8()), (0, 0))
        self.assertEqual(play(biased, SecurityFloor(), V8()), (0.2, -0.2))
        self.assertEqual(play(biased, V8(), SecurityFloor()), (0, 0))


if __name__ == "__main__":
    main()
