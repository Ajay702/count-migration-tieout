import datetime as dt
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from tieout import count_api  # noqa: E402
from tieout.assign import hungarian, assign_with_reject  # noqa: E402
from tieout.engine import run, fix_and_retie  # noqa: E402
from tieout.explain import classify_pair, swaps  # noqa: E402
from tieout.fixes import apply_corrections  # noqa: E402
from tieout.match import _subset_sum  # noqa: E402
from tieout.model import Entry, Line, to_cents, fmt  # noqa: E402
from tieout.sources import load_qbo_journal_csv  # noqa: E402
from tieout.tb import variance  # noqa: E402

D = dt.date


def E(id, date, pairs, memo="Rake", ref=None, seq=0):
    return Entry(id, date, [Line(a, c, a) for a, c in pairs], memo,
                 ref if ref is not None else id.upper(), seq)


def purchase(id, date, net, seq, memo="Rake"):
    tax = round(net * 0.19)
    return E(id, date, [("5000", net), ("1350", tax), ("2000", -(net + tax))], memo, seq=seq)


def book(n=40):
    """A small, realistic purchase/payment/sales ledger in the target chart."""
    out = []
    items = ["Rake", "Shovel", "Lawn Mower", "Garden Hose", "Wheelbarrow"]
    for i in range(n):
        d = D(2023, 1 + (i % 6), 3 + (i * 7) % 24)
        k = i % 3
        if k == 0:
            out.append(purchase(f"p_{i}", d, 1000 + 137 * i, len(out), items[i % 5]))
        elif k == 1:
            out.append(E(f"y_{i}", d, [("2000", 5000 + 91 * i), ("1010", -(5000 + 91 * i))],
                         items[i % 5], seq=len(out)))
        else:
            net = 2000 + 53 * i
            out.append(E(f"s_{i}", d, [("1200", net + round(net * .19)), ("4000", -net),
                                       ("2200", -round(net * .19))], items[i % 5], seq=len(out)))
    return out


def migrate(src):
    """Benign copy: new ids, same order, lines reversed, refs dropped on odd entries."""
    out = []
    for e in src:
        t = Entry("t-" + e.id, e.date, [Line(l.account, l.cents, l.account) for l in reversed(e.lines)],
                  e.memo, "" if e.seq % 2 else e.ref, e.seq)
        out.append(t)
    return out


class Money(unittest.TestCase):
    def test_cents(self):
        self.assertEqual(to_cents("112.42"), 11242)
        self.assertEqual(to_cents("0.1"), 10)
        self.assertEqual(fmt(-123456), "-1,234.56")

    def test_split_lines_collapse(self):
        a = E("a", D(2023, 1, 1), [("5000", 100), ("2000", -60), ("2000", -40)])
        self.assertEqual(a.vec(), {"5000": 100, "2000": -100})


class Assignment(unittest.TestCase):
    def test_hungarian_optimum(self):
        cost = [[4, 1, 3], [2, 0, 5], [3, 2, 2]]
        sol = hungarian(cost)
        self.assertEqual(sum(cost[i][j] for i, j in enumerate(sol)), 5)

    def test_reject_beats_bad_pair(self):
        pairs = assign_with_reject(2, 2, {(0, 0): 0.1, (1, 1): 0.9}, reject=0.25)
        self.assertEqual(pairs, [(0, 0)])

    def test_global_not_greedy(self):
        # greedy would take (0,0)=0.0 and strand row 1; optimum crosses
        pairs = assign_with_reject(2, 2, {(0, 0): 0.0, (0, 1): 0.05, (1, 0): 0.05}, reject=0.25)
        self.assertEqual(sorted(pairs), [(0, 1), (1, 0)])


class Classify(unittest.TestCase):
    s = purchase("p", D(2023, 3, 10), 56210, 0)

    def t(self, vec, date=None):
        return E("t", date or self.s.date, list(vec.items()))

    def test_sign_flip(self):
        self.assertEqual(classify_pair(self.s, self.t({a: -c for a, c in self.s.vec().items()}))[0], "sign_flip")

    def test_wrong_account(self):
        v = dict(self.s.vec())
        v["6500"] = v.pop("5000")
        r = classify_pair(self.s, self.t(v))
        self.assertEqual(r[0], "wrong_account")
        self.assertEqual(r[1]["moves"][0][:2], ("5000", "6500"))

    def test_transposition(self):
        v = dict(self.s.vec())
        v["5000"], v["2000"] = 52610, v["2000"] + 3600
        r = classify_pair(self.s, self.t(v))
        self.assertEqual(r[0], "transposition")
        self.assertIn(52610, swaps(56210))

    def test_divisible_by_nine_but_not_a_swap(self):
        v = dict(self.s.vec())
        v["5000"], v["2000"] = v["5000"] + 900, v["2000"] - 900
        self.assertIsNone(classify_pair(self.s, self.t(v)))

    def test_rounding(self):
        v = dict(self.s.vec())
        v["1350"] += 1
        v["2000"] -= 1
        self.assertEqual(classify_pair(self.s, self.t(v))[0], "rounding")

    def test_period_shift_and_benign_date(self):
        self.assertEqual(classify_pair(self.s, self.t(self.s.vec(), D(2023, 4, 1)))[0], "period_shift")
        self.assertEqual(classify_pair(self.s, self.t(self.s.vec(), D(2023, 3, 12)))[0], "benign_date")

    def test_unrelated(self):
        self.assertIsNone(classify_pair(self.s, purchase("q", self.s.date, 1999, 1)))


class SubsetSum(unittest.TestCase):
    def test_unique_and_ambiguous(self):
        d = D(2023, 5, 5)
        a = E("a", d, [("2000", 1000), ("1000", -1000)])
        b = E("b", d, [("2000", 2500), ("1000", -2500)])
        c = E("c", d, [("2000", 4000), ("1000", -4000)])
        batch = E("t", d, [("2000", 3500), ("1000", -3500)], "Cash payments batch")
        self.assertEqual({e.id for e in _subset_sum(batch, [a, b, c], {})}, {"a", "b"})
        b2 = E("b2", d, [("2000", 3000), ("1000", -3000)])
        a2 = E("a2", d, [("2000", 500), ("1000", -500)])
        self.assertIsNone(_subset_sum(batch, [a, b, a2, b2], {}))  # 1000+2500 and 500+3000


class TieOut(unittest.TestCase):
    def setUp(self):
        self.src = book()

    def test_clean_ties_to_the_penny(self):
        r = run(self.src, migrate(self.src))
        self.assertEqual(r.findings, [])
        self.assertTrue(r.certified)

    def test_each_fault_type_found_and_fixed(self):
        src = self.src
        tgt = migrate(src)
        by = {t.id: t for t in tgt}
        tgt.remove(by["t-p_0"])                                        # missing
        dup = by["t-y_1"]
        tgt.append(Entry("t-dup", dup.date, list(dup.lines), dup.memo, dup.ref, 999))  # duplicate
        by["t-s_2"].lines = [Line(l.account, -l.cents, l.account) for l in by["t-s_2"].lines]  # sign flip
        by["t-p_3"].lines = [Line("6500" if l.account == "5000" else l.account, l.cents, l.account)
                             for l in by["t-p_3"].lines]                 # wrong account
        by["t-y_4"].date = D(2023, 6, 2)                                # period shift (May -> June)
        tgt.append(Entry("t-plug", D(2023, 2, 28), [Line("1010", 12345), Line("3000", -12345)],
                         "Opening balance adjustment", "", 1000))      # plug
        for t in tgt:
            t._vec = None
        r = run(src, tgt)
        types = sorted(f.type for f in r.findings)
        self.assertEqual(types, sorted(["missing", "duplicate", "sign_flip", "wrong_account",
                                        "period_shift", "ob_plug"]))
        self.assertAlmostEqual(r.explained_share(), 1.0)
        fixed, r2 = fix_and_retie(src, tgt, r)
        self.assertEqual(variance(src, fixed), {})
        self.assertTrue(r2.certified)
        # idempotent: applying again posts nothing new
        again = apply_corrections(fixed, r2.findings)
        self.assertEqual(len(again), len(fixed))

    def test_cancelling_faults_invisible_to_tb_but_found(self):
        d1, d2 = D(2023, 2, 3), D(2023, 2, 17)
        x = purchase("x", d1, 11242, 0)
        y = purchase("y", d2, 11242, 1)
        src = [x, y] + [e for e in self.src]
        for i, e in enumerate(src):
            e.seq = i
        tgt = migrate(src)
        tgt = [t for t in tgt if t.id != "t-x"]
        ty = next(t for t in tgt if t.id == "t-y")
        tgt.append(Entry("t-y-again", ty.date, list(ty.lines), ty.memo, ty.ref, 10_000))
        self.assertEqual(variance(src, tgt), {})       # the TB diff sees nothing
        r = run(src, tgt)
        self.assertEqual(sorted(f.type for f in r.findings), ["duplicate", "missing"])
        self.assertFalse(r.certified)

    def test_corrections_balance(self):
        tgt = migrate(self.src)
        tgt[5].date = D(2023, 12, 30)
        for f in run(self.src, tgt).findings:
            for j in f.correction:
                self.assertEqual(sum(l["cents"] for l in j["lines"]), 0)


class Adapters(unittest.TestCase):
    def test_count_api_round_trip(self):
        src = book(12)
        tgt = migrate(src)
        rows = count_api.journal_lines_payload(tgt, dt.datetime(2026, 12, 1))
        coa = count_api.parse_coa({"data": count_api.coa_payload(tgt)})
        back = count_api.parse_journal_lines({"data": json.loads(json.dumps(rows))}, coa)
        self.assertEqual([e.vec() for e in back], [e.vec() for e in tgt])
        self.assertEqual(count_api.balance_check(back, coa), [])
        # a dropped page shows up against systemBalance
        partial = count_api.parse_journal_lines({"data": rows[:-3]}, coa)
        self.assertTrue(count_api.balance_check(partial, coa))

    def test_fixture_dir_ties(self):
        fx = os.path.join(os.path.dirname(os.path.dirname(HERE)), "fixtures", "count-api")
        entries, coa = count_api.load_fixture_dir(fx)
        self.assertTrue(entries)
        self.assertTrue(all(e.balanced() for e in entries))
        self.assertEqual(count_api.balance_check(entries, coa), [])

    def test_qbo_journal_csv(self):
        p = os.path.join(os.path.dirname(os.path.dirname(HERE)), "fixtures", "qbo-journal.csv")
        es = load_qbo_journal_csv(p)
        self.assertEqual(len(es), 3)
        self.assertTrue(all(e.balanced() for e in es))
        self.assertEqual(es[0].vec(), {"3400": 11242, "1576": 2136, "1600": -13378})


if __name__ == "__main__":
    unittest.main()
