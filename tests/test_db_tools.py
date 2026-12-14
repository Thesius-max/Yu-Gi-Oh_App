"""
Datenschicht der Deck-Werkzeuge: Small-World-Bruecken, Deck-Statistik,
Aufdecken-/Verbannen-Rechner und Zieh-Chancen (Spielfeld). Gegen eine
Temp-Kopie der Dev-DB; erwartete Werte werden aus der Kopie abgeleitet.
"""

from __future__ import annotations

import itertools
import math
import unittest

import yugioh_db as ydb
from yugioh_db import analysis

from tests._support import DevDbTestCase

PROPS = analysis.SMALL_WORLD_PROPS


def _same(a, b, prop) -> bool:
    """Python-Gegenstueck der SQL-Regel: NULL und ATK/DEF '?' (-1) nie gleich."""
    x, y = a[prop], b[prop]
    if x is None or y is None:
        return False
    if prop in ("atk", "def") and x < 0:
        return False
    return x == y


def _matches(a, b) -> list[str]:
    return [p for p in PROPS if _same(a, b, p)]


class MathTests(unittest.TestCase):
    def test_distribution_sums_to_one_and_matches_at_least(self):
        dist = ydb.hypergeom_distribution(40, 3, 6)
        self.assertEqual(len(dist), 4)
        self.assertAlmostEqual(sum(dist), 1.0)
        self.assertAlmostEqual(1 - dist[0], ydb.hypergeom_at_least(40, 3, 6))
        self.assertAlmostEqual(dist[3], math.comb(37, 3) / math.comb(40, 6))
        self.assertEqual(ydb.hypergeom_distribution(0, 0, 0), [1.0])

    def test_keep_after_banish(self):
        # Pot of Desires: 10 von 40 verdeckt, 3 Zielkopien.
        p_all = math.comb(37, 7) / math.comb(40, 10)
        self.assertAlmostEqual(ydb.prob_keep_after_banish(40, 3, 10), 1 - p_all)
        # Mindestens 2 bleiben = hoechstens 1 verbannt.
        dist = ydb.hypergeom_distribution(40, 3, 10)
        self.assertAlmostEqual(ydb.prob_keep_after_banish(40, 3, 10, 2),
                               dist[0] + dist[1])
        self.assertEqual(ydb.prob_keep_after_banish(40, 0, 10), 0.0)
        self.assertEqual(ydb.prob_keep_after_banish(40, 3, 0), 1.0)
        self.assertEqual(ydb.prob_keep_after_banish(40, 3, 40), 0.0)
        self.assertEqual(ydb.prob_keep_after_banish(40, 3, 10, 0), 1.0)
        # Unsinn wird gekappt statt geworfen.
        self.assertEqual(ydb.prob_keep_after_banish(5, 9, 99), 0.0)

    def test_draw_chances_from_counts_only(self):
        counts = {1: 3, 2: 1, 3: 0}
        odds = ydb.draw_chances(counts, 2)
        self.assertAlmostEqual(odds[1], ydb.hypergeom_at_least(4, 3, 2))
        self.assertEqual(odds[2], 0.5)
        self.assertEqual(odds[3], 0.0)
        self.assertEqual(ydb.draw_chances({7: 2}, 5), {7: 1.0})
        self.assertEqual(ydb.draw_chances({}, 1), {})


class SmallWorldTests(DevDbTestCase):
    COLS = "id, COALESCE(name_de, name) AS name, race, attribute, level, atk, def"

    def _card(self, cid):
        return self.query(f"SELECT {self.COLS} FROM cards WHERE id = ?", (cid,))[0]

    def _deck_monsters(self, deck):
        return self.query(
            f"""SELECT {self.COLS} FROM cards WHERE id IN
                (SELECT card_id FROM deck_cards WHERE deck_id = ? AND zone = 'main')
                AND type LIKE '%Monster%' AND level IS NOT NULL
                ORDER BY id""", (deck,))

    def test_bridges_in_deck_follow_exactly_one_rule(self):
        deck = self.own_deck()
        mons = self._deck_monsters(deck)
        self.assertGreater(len(mons), 3)
        checked = 0
        for hand, target in itertools.permutations(mons[:6], 2):
            res = ydb.small_world_bridges(self.db, hand["id"], target["id"], deck)
            self.assertIsNone(res["problem"])
            expected = sorted(
                b["id"] for b in mons
                if len(_matches(hand, b)) == 1 and len(_matches(b, target)) == 1)
            got = sorted(b["card_id"] for b in res["bridges"])
            self.assertEqual(got, expected, (hand["name"], target["name"]))
            for b in res["bridges"]:
                self.assertEqual(b["hand_match"], _matches(hand, b)[0])
                self.assertEqual(b["target_match"], _matches(b, target)[0])
                self.assertGreater(b["copies"], 0)
                checked += 1
        self.assertGreater(checked, 0, "Dev-DB-Deck liefert keine Bruecke")

    def test_unknown_atk_never_matches(self):
        # Zwei echte Main-Deck-Monster mit ATK '?' (-1): stimmen nur im ATK
        # "ueberein" und duerfen darum nicht als Bruecke gelten.
        rows = self.query(
            f"""SELECT {self.COLS} FROM cards WHERE atk = -1 AND level IS NOT NULL
                AND type LIKE '%Monster%' AND frame_type IN ('effect', 'normal')
                ORDER BY id""")
        self.assertGreaterEqual(len(rows), 2, "Dev-DB braucht Monster mit ATK ?")
        a = rows[0]
        partner = next((b for b in rows[1:] if not _matches(a, b)), None)
        self.assertIsNotNone(partner)
        # a -> partner haette sonst genau eine Uebereinstimmung (ATK -1).
        bridges = ydb.small_world_bridges(self.db, a["id"], partner["id"])
        self.assertNotIn(partner["id"], [b["card_id"] for b in bridges["bridges"]])
        for b in bridges["bridges"]:
            self.assertNotEqual(b["hand_match"], "atk")
            self.assertNotEqual(b["target_match"], "atk")

    def test_all_cards_sorted_with_ownership(self):
        deck = self.own_deck()
        mons = self._deck_monsters(deck)
        hand, target = mons[0], mons[1]
        res = ydb.small_world_bridges(self.db, hand["id"], target["id"])
        in_deck = ydb.small_world_bridges(self.db, hand["id"], target["id"], deck)
        names = [b["name"] for b in res["bridges"]]
        self.assertEqual(names, sorted(names, key=lambda n: (ydb.name_sort_key(n), n)))
        self.assertTrue({b["card_id"] for b in in_deck["bridges"]}
                        <= {b["card_id"] for b in res["bridges"]})
        self.assertTrue(all(b["copies"] is None for b in res["bridges"]))
        for b in res["bridges"][:20]:
            owned = self.scalar(
                "SELECT COALESCE(SUM(quantity), 0) FROM collection WHERE card_id = ?",
                (b["card_id"],))
            self.assertEqual(b["owned"], owned)

    def test_ineligible_cards_report_problem(self):
        mon = self.main_ids(1)[0]
        for bad in (self.extra_ids(1)[0], self.spell_ids(1)[0]):
            res = ydb.small_world_bridges(self.db, bad, mon)
            self.assertIn("Handkarte", res["problem"])
            self.assertEqual(res["bridges"], [])
            res = ydb.small_world_bridges(self.db, mon, bad)
            self.assertIn("Zielkarte", res["problem"])
        self.assertEqual(ydb.small_world_bridges(self.db, -5, mon)["problem"],
                         "Karte nicht gefunden.")

    def test_candidates_are_level_monsters_of_main(self):
        deck = self.own_deck()
        cands = ydb.small_world_candidates(self.db, deck)
        self.assertEqual({c["card_id"] for c in cands},
                         {r["id"] for r in self._deck_monsters(deck)})
        self.assertEqual(ydb.small_world_candidates(self.db, -1), [])


class CompositionTests(DevDbTestCase):
    def test_main_composition_matches_deck(self):
        deck = self.own_deck("Sky Striker")
        comp = ydb.deck_composition(self.db, deck)
        self.assertEqual(comp["total"], ydb.deck_counts(self.db, deck)["main"])
        self.assertEqual(sum(comp["categories"].values()), comp["total"])
        monsters = comp["categories"]["monster"]
        self.assertEqual(sum(n for _, n in comp["attributes"]), monsters)
        self.assertEqual(sum(n for _, n in comp["races"]), monsters)
        self.assertEqual(sum(n for _, n in comp["levels"]), monsters)
        self.assertEqual(sum(n for _, n in comp["spell_kinds"]),
                         comp["categories"]["spell"])
        self.assertEqual(sum(n for _, n in comp["archetypes"]) + comp["no_archetype"],
                         comp["total"])
        self.assertEqual([lv for lv, _ in comp["levels"]],
                         sorted(lv for lv, _ in comp["levels"]))
        counts = [n for _, n in comp["races"]]
        self.assertEqual(counts, sorted(counts, reverse=True))
        expected = self.scalar(
            """SELECT 1.0 * SUM(c.atk * dc.quantity) / SUM(dc.quantity)
               FROM deck_cards dc JOIN cards c ON c.id = dc.card_id
               WHERE dc.deck_id = ? AND dc.zone = 'main'
                 AND c.type LIKE '%Monster%' AND c.atk >= 0""", (deck,))
        self.assertAlmostEqual(comp["avg_atk"], expected)

    def test_extra_zone_counts_kinds_not_levels(self):
        deck = self.own_deck()
        comp = ydb.deck_composition(self.db, deck, ("extra",))
        self.assertEqual(comp["total"], ydb.deck_counts(self.db, deck)["extra"])
        self.assertGreater(comp["total"], 0)
        self.assertEqual(comp["levels"], [])
        self.assertEqual(sum(n for _, n in comp["extra_kinds"]), comp["total"])

    def test_unknown_atk_excluded_from_average(self):
        deck = ydb.create_deck(self.db, "AAA Statistik")
        unknown = self.pick_ids("atk = -1 AND frame_type = 'effect' AND level IS NOT NULL")[0]
        known = self.pick_ids("atk = 1800 AND frame_type = 'effect'")[0]
        ydb.add_card_to_deck(self.db, deck, unknown, count=2)
        ydb.add_card_to_deck(self.db, deck, known, count=1)
        comp = ydb.deck_composition(self.db, deck)
        self.assertEqual(comp["avg_atk"], 1800)
        self.assertEqual(comp["atk_unknown"], 2)
        empty = ydb.deck_composition(self.db, ydb.create_deck(self.db, "AAA leer"))
        self.assertEqual(empty["total"], 0)
        self.assertIsNone(empty["avg_atk"])


if __name__ == "__main__":
    unittest.main()
