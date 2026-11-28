"""Version 5: a payoff-reading modal agent with an outside source of randomness that
(A) exploits the opponent when it provably can,
(B) otherwise cooperates on a fair point F read off the payoff matrix (Löb-style, as FairBot),
(C) otherwise reads the opponent's committed policy and gives in to it probabilistically, with a
    probability chosen so that the opponent gets strictly less than its fair payoff in expectation
    (Samin, "An approach to giving in to threats without incentivizing them"; the Ultimatum /
    Chicken rule from planecrash), and
(D) otherwise plays its maxmin action.

Fair point.  F = the Nash bargaining solution over the convex hull of the pure outcomes, with the
pure maxmin values as the disagreement point, discretised: F is a mix of at most two pure
outcomes with weight a multiple of 1/NPUB, realised by the public draw r_pub.  Both players
compute the same F from the same matrix, so this is also the shared ordering the README asked for.

Checks, for my key (r_pub, r_c, r_f), with Con_k = not Box_k(bottom) (false at levels <= k of the chain,
so a PA+k check cannot fire vacuously) and strata k = 1..KMAX:
  A  for each opponent action b whose best response a gives me more than u_F (best b first), each k:
        Con_k and Box_k( the opponent plays b at every key against Const_a )            -> play a
     (the PrudentBot probe turned around: the opponent is exploitable if it plays b even against
     the constant agent that punishes b.  The implication form "I play a -> they play b" is not
     used because it passes vacuously whenever I don't play a.)
  B  Box_0( I play F at all my keys -> the opponent plays F at all its keys )            -> play F(r_pub)
  C  for each k, for each policy sigma the opponent might have at this r_pub:
        Con_k and Box_k( opponent plays sigma at every (r_pub, r_c, r_f) )
     -> respond to the distribution q(sigma): a* = my best response to q (ties -> my F action, then
        lowest index), v_give = opp payoff under a*, a_r = the action minimising the opponent's payoff
        against q (ties -> my payoff, then my F action), v_ref its payoff;
        if v_give <= v_F play a*;
        else give in (a*) when r_f < p*M, refuse (a_r) otherwise, p the largest multiple of 1/M
        strictly below (v_F - v_ref)/(v_give - v_ref)  (p = 0 if v_ref >= v_F).
     Policies read: with K = 1, "x when r_f < j else y" (what a stone, a FairBot or a V5 in tier C plays);
     with K > 1, a pure action per coarse draw r_c.
  D  maxmin action (ties -> my F action).
Strata: a PA+k check reads the chain from level k on, so an opponent whose policy settles only after
a few levels (another V5 reading me, say) is read at a higher stratum; checks are ordered A, B, then C
by stratum.  Tier C can take the agent below its own maxmin (it accepts a small probability of the
refused outcome, as the paper intends); tiers A, B, D cannot.
"""
from fractions import Fraction
from functools import lru_cache
from math import lcm

from rmodal import *

KMAX = 6

def maxmin_val(g, role):
    """Pure-strategy maxmin."""
    return max(min(g.u(role, a, b) for b in range(g.n(1 - role))) for a in range(g.n(role)))

def _exact_maxmin(g, role, cap=5):
    """Mixed-strategy maxmin (the security level): max over mixes x of min over b of sum_a x_a U(a, b).  Exact, by
    enumerating the vertices of the LP: a support S of my actions and an equalised set T of opponent actions with
    |S| = |T|, solved in rationals; pure actions are the |S| = 1 case.  Falls back to the pure maxmin above the cap
    (the Ultimatum, where the two coincide anyway).  A player can guarantee this by private mixing, so the fair
    point's disagreement payoff must be at least this: a 'fair' payoff below it is not fair and cannot be enforced."""
    from itertools import combinations
    nA, nB = g.n(role), g.n(1 - role)
    U = [[Fraction(str(g.u(role, a, b))) for b in range(nB)] for a in range(nA)]
    best = max(min(U[a]) for a in range(nA))
    if nA > cap or nB > cap: return best
    for k in range(2, min(nA, nB) + 1):
        for S in combinations(range(nA), k):
            for T in combinations(range(nB), k):
                # unknowns x_S (k) and v: sum_a x_a U(a,b) - v = 0 for b in T; sum_a x_a = 1
                M = [[U[a][b] for a in S] + [Fraction(-1), Fraction(0)] for b in T] + [[Fraction(1)] * k + [Fraction(0), Fraction(1)]]
                n = k + 1; ok = True
                for col in range(n):
                    piv = next((r for r in range(col, n) if M[r][col] != 0), None)
                    if piv is None: ok = False; break
                    M[col], M[piv] = M[piv], M[col]
                    M[col] = [x / M[col][col] for x in M[col]]
                    for r in range(n):
                        if r != col and M[r][col] != 0: M[r] = [x - M[r][col] * y for x, y in zip(M[r], M[col])]
                if not ok: continue
                x = [M[i][n] for i in range(k)]; v = M[k][n]
                if any(xi < 0 for xi in x): continue
                if all(sum(x[i] * U[S[i]][b] for i in range(k)) >= v for b in range(nB) if b not in T) and v > best: best = v
    return best

def maxmin_mixed(g, role, cap=5):
    value = _exact_maxmin(g, role, cap)
    return value if isinstance(g.u(role, 0, 0), Fraction) else float(value)


def exact_fair_point(g, npub, disagreement=None):
    """Select a two-outcome public lottery using exact feasibility and Nash scores."""
    if type(npub) is not int or npub < 1:
        raise ValueError("public draw size must be a positive integer")
    if disagreement is None:
        return _default_fair_point(g, npub, tuple((o, *pair) for o, pair in g.U.items()))
    return _grid_deal(g, npub, disagreement)


def _grid_deal(g, npub, disagreement, nearest=False):
    floors = tuple(Fraction(str(v)) for v in disagreement)
    pay = {o: tuple(Fraction(str(v)) for v in pair) for o, pair in g.U.items()}

    # Work in integer units of 1/(scale*npub), including security floors.
    scale = lcm(*(v.denominator for pair in pay.values() for v in pair),
                *(v.denominator for v in floors))
    units = {o: tuple(int(v * scale) for v in pair) for o, pair in pay.items()}
    d0, d1 = (int(v * scale) * npub for v in floors)
    dev = {(i, j): max(units[a, j][0] for a in range(g.n(0))) +
                   max(units[i, b][1] for b in range(g.n(1))) for i, j in units}
    best = None
    for i, (o1, (u1, v1)) in enumerate(units.items()):
        for j, (o2, (u2, v2)) in enumerate(units.items()):
            weights = (npub,) if o1 == o2 else range(npub + 1)
            for w in weights:
                u = w * u1 + (npub - w) * u2
                v = w * v1 + (npub - w) * v2
                shortfall = max(0, d0 - u, d1 - v)
                if shortfall and not nearest: continue
                score = (-shortfall, (u - d0) * (v - d1), u + v, o1 == o2, -abs(2 * w - npub),
                         -(dev[o1] + dev[o2]), -i, -j)
                if best is None or score > best[0]:
                    best = score, o1, o2, w, (Fraction(u, scale * npub), Fraction(v, scale * npub))
    if best is None:
        raise AssertionError("no public lottery meets both disagreement payoffs")
    _, o1, o2, w, uv = best
    pr = lambda p: o1[0] if p < w else o2[0]
    pc = lambda p: o1[1] if p < w else o2[1]
    desc = f"{o1}" if w == npub else (f"{o2}" if w == 0 else f"{w}/{npub} {o1} + {npub-w}/{npub} {o2}")
    return pr, pc, uv, desc


@lru_cache(maxsize=512)
def _default_fair_point(g, npub, _payoff_snapshot):
    # Game matrices are mutable; the snapshot also keys the memoised result.
    floors = _exact_maxmin(g, 0), _exact_maxmin(g, 1)
    # In a constant-sum game these security levels pin down one division.
    # On grids which cannot hit it, minimise the largest security shortfall.
    if constant_sum(g):
        return _grid_deal(g, npub, floors, nearest=True)
    try:
        return _grid_deal(g, npub, floors)
    except AssertionError:
        return _grid_deal(g, npub, (maxmin_val(g, 0), maxmin_val(g, 1)))


def fair_point(g, npub, disagreement=None):
    """Public bargaining result; preserve float payoffs for ordinary game reports."""
    pr, pc, uv, desc = exact_fair_point(g, npub, disagreement)
    if not isinstance(g.U[0, 0][0], Fraction):
        uv = tuple(map(float, uv))
    return pr, pc, uv, desc


class V5(RAgent):
    def __init__(self, name="V5", tiers=("A", "B", "C"), fair=None, kmax=KMAX, read="threshold", patience=0):
        super().__init__(name); self.tiers, self.fair, self.kmax, self.read = tiers, fair, kmax, read
        self.patience = patience
        self._consts, self._cache, self._fp = {}, {}, {}
    def const(self, a):
        if a not in self._consts: self._consts[a] = RConst(a, f"{self.name}-Ex{a}")
        return self._consts[a]
    def fairpoint(self, g, ctx):
        key = g, ctx.rnd.npub
        if key not in self._fp:
            self._fp[key] = (self.fair or exact_fair_point)(*key)
        return self._fp[key]
    def policies(self, nB, rnd):
        """Opponent policies read in tier C, each as a function (r_c, r_f) -> action."""
        if rnd.k == 1:
            forms = [(x, x, rnd.m) for x in range(nB)]
            if self.read == "threshold":   # read="pure" reads only pure policies (cheap for games with many actions)
                forms += [(x, y, j) for x in range(nB) for y in range(nB) if x != y for j in range(1, rnd.m)]
            return [lambda c, f, x=x, y=y, j=j: x if f < j else y for x, y, j in forms]
        return [lambda c, f, s=s: s[c] for s in product(range(nB), repeat=rnd.k)]
    def build(self, g, role, me, opp, ctx):
        """Conditions shared by all my keys against this opponent (formula objects are reused so the
        evaluator memoises each box once per level)."""
        rnd = ctx.rnd; nA, nB = g.n(role), g.n(1 - role)
        U = lambda a, b: g.u(role, a, b); V = lambda a, b: g.u(1 - role, b, a)
        pr, pc, uv, _ = self.fairpoint(g, ctx)
        myF, opF = (pr, pc) if role == 0 else (pc, pr)
        uF, vF = (uv[role], uv[1 - role])
        # guard for a PA+k check: Con_{k+D} = not Box_{k+D}(bottom), false at levels <= k+D, so the check can first
        # fire at level k+D+1, after the box has been read over levels k..k+D (D = patience): a one-level transient
        # in the opponent's play (its tier-B/D play before it has read me) is not mistaken for its policy.
        con = {k: Not(Box(Bot(), k + self.patience)) for k in range(1, self.kmax + 1)}
        # tier A waits one level longer than tier C: an opponent that is itself waiting to read a constant bot
        # plays its fallback for exactly `patience` levels, and that fallback must not be read as its policy
        conA = {k: Not(Box(Bot(), k + self.patience + 1)) for k in range(1, self.kmax + 1)}
        A = []
        for b in range(nB):
            a = max(range(nA), key=lambda x: (U(x, b), -x))
            if U(a, b) > uF:
                ex = self.const(a)
                for k in range(1, self.kmax + 1):
                    # exploitable: it plays b against the constant that punishes b AND against me (swerving against a
                    # stone is not swerving against an agent whose commitment is only provable in a stronger theory)
                    A.append((-U(a, b), k, And(conA[k], Box(ctx.plays((opp[0], ex, 1 - role), lambda p, b=b: b), k),
                                               Box(ctx.plays(opp, lambda p, b=b: b), k)), a))
        A.sort(key=lambda t: (t[1], t[0]))   # stratum first (so nothing fires late for a weaker reason), then best payoff
        B = Box(Imp(ctx.plays(me, myF), ctx.plays(opp, opF)))
        C = {}
        for p in range(rnd.npub):
            lst = []
            fme = myF(p)
            for sigma in self.policies(nB, rnd):
                draws = [(c, f) for c in range(rnd.k) for f in range(rnd.m)]
                q = [sum(sigma(c, f) == b for c, f in draws) / len(draws) for b in range(nB)]
                myev = lambda a: sum(q[b] * U(a, b) for b in range(nB))
                opev = lambda a: sum(q[b] * V(a, b) for b in range(nB))
                a_star = max(range(nA), key=lambda a: (myev(a), a == fme, -a))
                v_give = opev(a_star)
                a_ref = min(range(nA), key=lambda a: (opev(a), -myev(a), a != fme, a))
                v_ref = opev(a_ref)
                if v_give <= vF: pm = rnd.m
                elif v_ref >= vF: pm = 0
                else:
                    thr = (vF - v_ref) / (v_give - v_ref)
                    pm = max(i for i in range(rnd.m + 1) if i / rnd.m < thr)
                body = And(*[Var((opp[0], opp[1], opp[2], p, c, f), sigma(c, f)) for c, f in draws])
                for k in range(1, self.kmax + 1):
                    lst.append((k, And(con[k], Box(body, k)), a_star, a_ref, pm))
            lst.sort(key=lambda t: t[0])
            C[p] = lst
        mm = maxmin_val(g, role)
        mmact = max(range(nA), key=lambda a: (min(U(a, b) for b in range(nB)), a == myF(0), -a))
        return dict(A=A, B=B, C=C, myF=myF, uF=uF, vF=vF, maxmin=mmact)
    def program(self, g, role, me, opp, r, ctx):
        s = self.match_spec(g, role, me, opp, ctx); p, c, f = r
        dl = []
        if "A" in self.tiers: dl += [(cond, a) for _, _, cond, a in s["A"]]
        if "B" in self.tiers: dl.append((s["B"], s["myF"](p)))
        if "C" in self.tiers:
            dl += [(cond, a_star if f < pm else a_ref) for _, cond, a_star, a_ref, pm in s["C"][p]]
        return dl, s["maxmin"]

def fair_shapley(g, npub, disagreement=None):
    """Equal split of the surplus over the maxmin values, realised as a mix of pure outcomes by the public draw
    (what the two-player Shapley value with v({i}) = maxmin_i gives when the split can be carried out by
    coordinating on who does what at random).  Exact equal gains on the sum-maximising face are reachable only
    when that face is a segment, so the target is the hull point maximising min(gain_1, gain_2) (the egalitarian
    solution), ties to the larger sum; it is always reachable by mixing.  Same interface as fair_point."""
    if disagreement is None:
        try: return fair_shapley(g, npub, (maxmin_mixed(g, 0), maxmin_mixed(g, 1)))
        except AssertionError: return fair_shapley(g, npub, (maxmin_val(g, 0), maxmin_val(g, 1)))
    outs = list(g.U)
    d = disagreement
    best = None
    for o1 in outs:
        for o2 in outs:
            for w in range(npub + 1):
                if o1 == o2 and w != npub: continue
                lam = w / npub
                u = lam * g.U[o1][0] + (1 - lam) * g.U[o2][0]
                v = lam * g.U[o1][1] + (1 - lam) * g.U[o2][1]
                if u < d[0] or v < d[1]: continue
                score = (min(u - d[0], v - d[1]), u + v, -abs(2 * w - npub), -outs.index(o1), -outs.index(o2))
                if best is None or score > best[0]: best = (score, o1, o2, w, (u, v))
    _, o1, o2, w, uv = best
    pr = lambda p: o1[0] if p < w else o2[0]
    pc = lambda p: o1[1] if p < w else o2[1]
    desc = f"{o1}" if w == npub else (f"{o2}" if w == 0 else f"{w}/{npub} {o1} + {npub-w}/{npub} {o2}")
    return pr, pc, uv, desc


# ---------------------------------------------------------------------------------------------------------------
# Level-0 rock (V5R).  Being a rock that a PA-reasoner can see means playing the rock's action from the first
# level of the chain, before anything is known about the opponent (a PA-provable commitment is true at level 0).
# That is incompatible with being PA-verifiable as a cooperator in the same game, so the choice is made per game,
# from the matrix alone, and both players compute the same answer (like the fair point):
#   rock-safe for both seats: the exploit action a against the opponent's maxmin action (a reciprocator's natural
#       fallback) pays at least the fair payoff, so a reciprocator that sees the rock and falls back costs nothing;
#   not constant-sum (there is a cooperative surplus to protect);
#   copies of the rock agent still reach the fair point in this game (checked by evaluating the matrix).
# In such games tier A is unguarded (fires at level 0); elsewhere V5 is unchanged.  Chicken qualifies; the PD,
# Stag Hunt, BoS, coordination games and Matching Pennies do not.
# ---------------------------------------------------------------------------------------------------------------
def rock_safe(g, role, uv):
    nA, nB = g.n(role), g.n(1 - role); U = lambda a, b: g.u(role, a, b)
    mm_opp = max(range(nB), key=lambda y: (min(g.u(1 - role, y, x) for x in range(nA)), -y))
    best = None
    for b in range(nB):
        a = max(range(nA), key=lambda x: (U(x, b), -x))
        if U(a, b) > uv[role] and (best is None or U(a, b) > best[0]): best = (U(a, b), a, b)
    return best is not None and U(best[1], mm_opp) >= uv[role]

def constant_sum(g):
    s = {u[0] + u[1] for u in g.U.values()}; return len(s) == 1

_rock_gate = {}
def rock_gate(g, rnd, fair=None):
    key = (g.name, rnd.npub, rnd.k, rnd.m)
    if key not in _rock_gate:
        uv = (fair or fair_point)(g, rnd.npub)[2]
        ok = rock_safe(g, 0, uv) and rock_safe(g, 1, uv) and not constant_sum(g)
        if ok:
            from rmodal import RCtx, rplay
            ctx = RCtx(g, rnd); X = V5R("rock-test", rock="always", fair=fair); Y = V5R("rock-test'", rock="always", fair=fair)
            px, py, s, ev = rplay(g, X, Y, ctx, N=60)
            ok = abs(ev[0] - uv[0]) < 1e-9 and abs(ev[1] - uv[1]) < 1e-9
        _rock_gate[key] = ok
    return _rock_gate[key]

class V5R(V5):
    """V5 with a level-0 rock in games where the gate above passes.  rock="auto" | "always" | "never"."""
    def __init__(self, name="V5R", rock="auto", **kw):
        super().__init__(name, **kw); self.rock = rock
    def build(self, g, role, me, opp, ctx):
        s = V5.build(self, g, role, me, opp, ctx)
        use = self.rock == "always" or (self.rock == "auto" and rock_gate(g, ctx.rnd, self.fair))
        if not use: return s
        rnd = ctx.rnd; nA, nB = g.n(role), g.n(1 - role); U = lambda a, b: g.u(role, a, b)
        uv = self.fairpoint(g, ctx)[2]; A = []
        for b in range(nB):
            a = max(range(nA), key=lambda x: (U(x, b), -x))
            if U(a, b) > uv[role]:
                ex = self.const(a)
                for k in range(1, self.kmax + 1):   # unguarded: Box_{k-1}, true at level 0
                    A.append((-U(a, b), k, And(Box(ctx.plays((opp[0], ex, 1 - role), lambda p, b=b: b), k - 1),
                                               Box(ctx.plays(opp, lambda p, b=b: b), k - 1)), a))
        A.sort(key=lambda t: (t[1], t[0])); s["A"] = A
        return s
