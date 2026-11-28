from fractions import Fraction
from unittest import TestCase, main

from rmodal import R, RCtx, rplay
from run import G
from tournament import DEFAULT_PUBLIC_OUTCOMES
from v5 import exact_fair_point
from v8 import V8


class PublicResolutionTests(TestCase):
    def test_bargain_and_play_across_resolutions(self):
        game = G("BiasedPennies", (["A", "B"], ["H", "T"]),
                 [[(v, -v) for v in row] for row in ((3, -1), (-1, 1))])
        row, column = V8(), V8()
        for n, value in ((2, 0), (3, Fraction(1, 3)), (4, Fraction(1, 2)),
                         (DEFAULT_PUBLIC_OUTCOMES, Fraction(1, 3)), (8, Fraction(1, 4)),
                         (12, Fraction(1, 3)), (16, Fraction(3, 8))):
            with self.subTest(n=n):
                rnd = R(npub=n, k=1, m=10)
                target = exact_fair_point(game, n)[2]
                self.assertEqual(target, (value, -value))
                x, y, _, _ = rplay(game, row, column, RCtx(game, rnd), N=40)
                total = sum(game.U[x[p, 0, a], y[p, 0, b]][0] for p in range(n)
                            for a in range(rnd.m) for b in range(rnd.m))
                self.assertEqual(Fraction(total, n * rnd.m ** 2), value)

    def test_randomness_dimensions(self):
        for bad in (0, -1, 1.5):
            with self.assertRaises(ValueError):
                R(npub=bad)
            with self.assertRaises(ValueError):
                R(m=bad)


if __name__ == "__main__":
    main()
