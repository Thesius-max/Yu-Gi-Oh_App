"""
Datenschicht: Wunschliste, Ueberschuss-/Tauschliste, Einkaufsliste mit
Wuenschen und Vergleich eigener Decks -- gegen eine Temp-Kopie der Dev-DB.
"""

from __future__ import annotations

import unittest

import yugioh_db as ydb

from tests._support import CardIdsTestCase


class WishlistTests(CardIdsTestCase):
    def test_add_raises_never_lowers_and_merges_notes(self):
        card = self.unowned_id
        self.assertEqual(ydb.wishlist_quantity(self.db, card), 0)
        self.assertEqual(ydb.add_to_wishlist(self.db, card, 2, notes="Turnier"), 2)
        self.assertEqual(ydb.add_to_wishlist(self.db, card, 1, notes="billig"), 2)
        [w] = [w for w in ydb.list_wishlist(self.db) if w["card_id"] == card]
        self.assertEqual((w["quantity"], w["owned"], w["missing"], w["notes"]),
                         (2, 0, 2, "Turnier; billig"))
        self.assertIsNotNone(w["added"])
        with self.assertRaises(ValueError):
            ydb.add_to_wishlist(self.db, -12345)

    def test_quantity_notes_remove(self):
        card = self.unowned_id
        ydb.add_to_wishlist(self.db, card)
        ydb.set_wishlist_quantity(self.db, card, 3)
        self.assertEqual(ydb.wishlist_quantity(self.db, card), 3)
        ydb.set_wishlist_notes(self.db, card, "  ")
        self.assertIsNone(ydb.list_wishlist(self.db)[0]["notes"])
        ydb.set_wishlist_quantity(self.db, card, 0)          # 0 entfernt
        self.assertEqual(ydb.list_wishlist(self.db), [])

    def test_remove_fulfilled(self):
        a, b = self.unowned_ids(2)
        ydb.add_to_wishlist(self.db, a, 2)
        ydb.add_to_wishlist(self.db, b, 1)
        ydb.add_to_collection(self.db, a, 1)
        ydb.add_to_collection(self.db, b, 1)
        self.assertEqual(ydb.remove_fulfilled_wishes(self.db), 1)
        self.assertEqual([w["card_id"] for w in ydb.list_wishlist(self.db)], [a])

    def test_shopping_list_includes_wishes(self):
        card = self.unowned_id
        base = ydb.shopping_list(self.db)
        ydb.add_to_wishlist(self.db, card, 2)
        items = {i["card_id"]: i for i in ydb.shopping_list(self.db)}
        self.assertEqual((items[card]["needed"], items[card]["missing"],
                          items[card]["wish"], items[card]["decks"]), (2, 2, 2, []))
        self.assertEqual(len(ydb.shopping_list(self.db, include_wishlist=False)), len(base))
        # Bedarf = max(Decks, Wunsch): eine Deck-Karte mit kleinerem Wunsch
        # aendert nichts; ein groesserer Wunsch hebt den Bedarf.
        deck = self.own_deck()
        dc = ydb.deck_cards(self.db, deck, "main")[0]
        needed = ydb.card_bound_in_decks(self.db, dc["card_id"])
        owned = self.scalar("SELECT COALESCE(SUM(quantity),0) FROM collection "
                            "WHERE card_id = ?", (dc["card_id"],))
        ydb.add_to_wishlist(self.db, dc["card_id"], max(needed, owned) + 1)
        item = {i["card_id"]: i for i in ydb.shopping_list(self.db)}[dc["card_id"]]
        self.assertEqual(item["needed"], max(needed, owned) + 1)
        self.assertEqual(item["missing"], item["needed"] - owned)
        self.assertTrue(item["decks"])
        text = ydb.export_shopping_list_text(self.db)
        self.assertIn(f"Wunschliste {item['wish']}x", text)

    def test_exports(self):
        card = self.unowned_id
        ydb.add_to_wishlist(self.db, card, 2, notes="Notiz")
        text = ydb.export_wishlist_text(self.db)
        self.assertIn("2 Kopie(n) fehlen", text)
        self.assertIn("— Notiz", text)
        lines = ydb.export_wishlist_csv(self.db).strip().splitlines()
        self.assertEqual(lines[0].split(";")[0], "Wunsch")
        self.assertEqual(len(lines), 2)

    def test_backup_summary_counts_wishes(self):
        ydb.add_to_wishlist(self.db, self.unowned_id)
        self.assertEqual(ydb.inspect_backup(self.db)["wishlist"], 1)


class DeckShortageWishTests(CardIdsTestCase):
    def test_shortages_become_wishes(self):
        a, b, c = self.unowned_ids(3)
        deck = ydb.create_deck(self.db, "Probe")
        other = ydb.create_deck(self.db, "Anderes")
        ydb.add_card_to_deck(self.db, deck, a, count=3)
        ydb.add_card_to_deck(self.db, deck, b, count=2)
        ydb.add_card_to_deck(self.db, deck, c, count=1)
        ydb.add_card_to_deck(self.db, other, b, count=1)   # bindet 1 Kopie von b
        ydb.add_to_collection(self.db, a, 1)
        ydb.add_to_collection(self.db, b, 2)
        ydb.add_to_collection(self.db, c, 1)                # c gedeckt
        ydb.add_to_wishlist(self.db, a, 3, notes="schon da")
        changed = ydb.wish_deck_shortages(self.db, deck)
        # a: Ziel 3 stand schon -> unveraendert; b: Bestand 2 + fehlt 1 = 3.
        self.assertEqual([(x["card_id"], x["quantity"]) for x in changed], [(b, 3)])
        self.assertEqual(ydb.wishlist_card_ids(self.db), {a: 3, b: 3})
        self.assertEqual(ydb.wish_deck_shortages(self.db, deck), [])
        # Einkaufsliste: Bedarf b = max(Decks 3, Wunsch 3) -> fehlt 1.
        item = {i["card_id"]: i for i in ydb.shopping_list(self.db)}[b]
        self.assertEqual(item["missing"], 1)


class WishlistDeckAndUsageTests(CardIdsTestCase):
    def test_wishes_know_their_decks(self):
        a, b = self.unowned_ids(2)
        own = ydb.create_deck(self.db, "Eigen")
        ref = ydb.create_deck(self.db, "Meta", kind="reference")
        ydb.add_card_to_deck(self.db, own, a, count=2)
        ydb.add_card_to_deck(self.db, ref, b, count=3)      # Referenz zaehlt nicht
        ydb.add_to_wishlist(self.db, a, 2)
        ydb.add_to_wishlist(self.db, b)
        items = {w["card_id"]: w for w in ydb.list_wishlist(self.db)}
        self.assertEqual((items[a]["decks"], items[a]["deck_ids"]), ([("Eigen", 2)], [own]))
        self.assertEqual(items[b]["decks"], [])
        self.assertEqual([w["card_id"] for w in ydb.list_wishlist(self.db, deck_id=own)], [a])
        self.assertEqual([w["card_id"] for w in ydb.list_wishlist(self.db, without_deck=True)], [b])
        text = ydb.export_wishlist_text(self.db, deck_id=own, scope="für Eigen")
        self.assertTrue(text.startswith("Wunschliste — für Eigen"))
        self.assertIn("für Eigen 2x", text)
        csv_lines = ydb.export_wishlist_csv(self.db).strip().splitlines()
        self.assertIn("Decks", csv_lines[0].split(";"))
        self.assertEqual(len(csv_lines), 3)

    def test_collection_usage_filter(self):
        cards = {c["card_id"]: c for c in ydb.list_collection_cards(self.db)}
        free = {c["card_id"] for c in ydb.list_collection_cards(self.db, usage="free")}
        in_decks = {c["card_id"] for c in ydb.list_collection_cards(self.db, usage="in_decks")}
        self.assertTrue(free and in_decks)
        for cid, c in cards.items():
            bound = ydb.card_bound_in_decks(self.db, cid)
            self.assertEqual(cid in free, c["quantity"] > bound, cid)
            self.assertEqual(cid in in_decks, bound > 0, cid)
        # Ohne Wuensche = Ueberschussliste ohne 'behalten'.
        self.assertEqual(free, {i["card_id"] for i in ydb.collection_surplus(self.db)})
        # Filter wirkt je Karte: alle Drucke bleiben.
        cid = next(iter(free))
        [card] = [c for c in ydb.list_collection_cards(self.db, usage="free")
                  if c["card_id"] == cid]
        self.assertEqual(card["quantity"], cards[cid]["quantity"])
        self.assertEqual(ydb.list_collection_cards(self.db, usage="wish"), [])
        ydb.add_to_wishlist(self.db, cid, 1)
        self.assertEqual([c["card_id"] for c in
                          ydb.list_collection_cards(self.db, usage="wish")], [cid])
        self.assertIn("frei verfügbar", ydb.export_collection_text(self.db, usage="free")
                      .splitlines()[0])


class DeckShoppingAndGiveAwayTests(CardIdsTestCase):
    def test_deck_shopping_list_matches_availability(self):
        a, b = self.unowned_ids(2)
        deck = ydb.create_deck(self.db, "Probe")
        other = ydb.create_deck(self.db, "Anderes")
        ydb.add_card_to_deck(self.db, deck, a, count=2)
        ydb.add_card_to_deck(self.db, deck, b, count=1)
        ydb.add_card_to_deck(self.db, other, b, count=2)
        ydb.add_to_collection(self.db, b, 2)               # bindet „Anderes“
        ydb.add_to_wishlist(self.db, a, 3)
        items = {i["card_id"]: i for i in ydb.deck_shopping_list(self.db, deck)}
        self.assertEqual((items[a]["needed"], items[a]["missing"], items[a]["wish"]),
                         (2, 2, 3))
        self.assertEqual((items[b]["needed"], items[b]["missing"]), (1, 1))
        self.assertEqual(items[b]["decks"], [("Anderes", 2), ("Probe", 1)])
        avail = {x["card_id"]: x["missing"]
                 for x in ydb.deck_availability(self.db, deck) if x["missing"]}
        self.assertEqual({c: i["missing"] for c, i in items.items()}, avail)
        text = ydb.export_shopping_list_text(self.db, deck, "für Probe")
        self.assertTrue(text.startswith("Einkaufsliste — für Probe"))
        self.assertIn("Bedarf = dieses Deck", text)
        self.assertIn("# Einkaufsliste — für Probe",
                      ydb.export_shopping_list_markdown(self.db, deck, "für Probe"))
        csv_lines = ydb.export_shopping_list_csv(self.db, deck).strip().splitlines()
        self.assertEqual(len(csv_lines), 1 + len(items))
        empty = ydb.create_deck(self.db, "Leer")
        self.assertIn("dieses Deck ist aus dem Bestand baubar",
                      ydb.export_shopping_list_text(self.db, empty))

    def test_remove_collection_copies(self):
        card = self.unowned_id
        ydb.add_to_collection(self.db, card, 3, set_code="LOB-EN001")
        ydb.add_to_collection(self.db, card, 1)
        entries = {r["set_code"]: r for r in ydb.list_collection(self.db)
                   if r["card_id"] == card}
        n = ydb.remove_collection_copies(self.db, {
            entries["LOB-EN001"]["entry_id"]: 2, entries[None]["entry_id"]: 5})
        self.assertEqual(n, 3)                               # gedeckelt auf Bestand
        left = [(r["set_code"], r["quantity"]) for r in ydb.list_collection(self.db)
                if r["card_id"] == card]
        self.assertEqual(left, [("LOB-EN001", 1)])
        [s] = [s for s in ydb.collection_surplus(self.db) if s["card_id"] == card]
        self.assertEqual([e["entry_id"] for e in s["entries"]],
                         [entries["LOB-EN001"]["entry_id"]])


class DerivedViewsAndBatchTests(CardIdsTestCase):
    def test_helpers_match_views(self):
        owned = dict(self.query("SELECT card_id, owned FROM owned_per_card"))
        bound = dict(self.query("SELECT card_id, bound FROM bound_per_card"))
        self.assertTrue(owned and bound)
        ids = set(owned) | set(bound)
        rows = self.query(
            f"SELECT c.id, {ydb.owned_sql('c.id')} AS o, {ydb.bound_sql('c.id')} AS b "
            f"FROM cards c WHERE c.id IN ({','.join(map(str, ids))})")
        for r in rows:
            self.assertEqual(r["o"], owned.get(r["id"], 0), r["id"])
            self.assertEqual(r["b"], bound.get(r["id"], 0), r["id"])
        # Referenz-Decks binden nichts.
        card = self.unowned_id
        ref = ydb.create_deck(self.db, "Meta", kind="reference")
        ydb.add_card_to_deck(self.db, ref, card, count=2)
        self.assertEqual(self.scalar(
            "SELECT COUNT(*) FROM bound_per_card WHERE card_id = ?", (card,)), 0)

    def test_free_means_surplus_everywhere(self):
        from yugioh_gui.repository import CardRepository
        card = self.unowned_id
        ydb.add_to_collection(self.db, card, 2)
        repo = CardRepository(self.db)
        def free_ids():
            coll = {c["card_id"] for c in ydb.list_collection_cards(self.db, usage="free")}
            search = {r["id"] for r in repo.query(ownership="free", limit=20000)}
            surplus = {i["card_id"] for i in ydb.collection_surplus(self.db)}
            self.assertEqual(coll, search)
            self.assertEqual(coll, surplus)
            return coll
        self.assertIn(card, free_ids())
        ydb.add_to_wishlist(self.db, card, 3)     # Wunsch 3 > Bestand 2
        self.assertNotIn(card, free_ids())
        ydb.set_wishlist_quantity(self.db, card, 1)
        self.assertIn(card, free_ids())
        [item] = [i for i in ydb.collection_surplus(self.db) if i["card_id"] == card]
        self.assertEqual((item["surplus"], item["wish"]), (1, 1))

    def test_views_are_recreated(self):
        with ydb._conn(self.db) as conn:
            conn.execute("DROP VIEW free_cards")
            conn.commit()
        ydb.ensure_schema(self.db)
        self.assertEqual(self.scalar(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'view' AND name IN "
            "('own_deck_cards', 'owned_per_card', 'bound_per_card', 'free_cards')"), 4)

    def test_surplus_uses_german_names(self):
        for item in ydb.collection_surplus(self.db)[:50]:
            card = self.query("SELECT name, name_de FROM cards WHERE id = ?",
                              (item["card_id"],))[0]
            self.assertEqual(item["name"], card["name_de"] or card["name"])

    def test_batches_are_atomic(self):
        a, b = self.unowned_ids(2)
        with self.assertRaises(ValueError):
            ydb.add_many_to_wishlist(self.db, [(a, 2), (-4711, 1)])
        self.assertEqual(ydb.wishlist_card_ids(self.db), {})
        ydb.add_to_wishlist(self.db, a, 3)
        self.assertEqual(ydb.add_many_to_wishlist(self.db, [(a, 2), (b, 1)]),
                         {a: (3, 3), b: (0, 1)})
        self.assertEqual(ydb.add_many_to_collection(self.db, [(a, 2), (b, 0), (a, 1)]), 3)
        prints = ydb.list_collection(self.db, card_id=a)
        self.assertEqual([(p["set_code"], p["quantity"]) for p in prints], [(None, 3)])
        self.assertEqual(ydb.list_collection(self.db, card_id=b), [])


class SurplusTests(CardIdsTestCase):
    def test_surplus_is_owned_minus_needed(self):
        items = {i["card_id"]: i for i in ydb.collection_surplus(self.db)}
        for c in ydb.list_collection_cards(self.db):
            bound = ydb.card_bound_in_decks(self.db, c["card_id"])
            expected = c["quantity"] - bound
            if expected > 0:
                self.assertEqual(items[c["card_id"]]["surplus"], expected)
                self.assertEqual(items[c["card_id"]]["bound"], bound)
            else:
                self.assertNotIn(c["card_id"], items)
        surplus = [i["surplus"] for i in items.values()]
        self.assertEqual([i["surplus"] for i in ydb.collection_surplus(self.db)],
                         sorted(surplus, reverse=True))

    def test_keep_and_wishlist_reduce_surplus(self):
        card = self.unowned_id
        ydb.add_to_collection(self.db, card, 4)
        get = lambda **kw: {i["card_id"]: i for i in
                            ydb.collection_surplus(self.db, **kw)}.get(card)
        self.assertEqual(get()["surplus"], 4)
        self.assertEqual(get(keep=3)["surplus"], 1)
        ydb.add_to_wishlist(self.db, card, 2)
        self.assertEqual(get()["surplus"], 2)
        self.assertEqual(get(keep=3)["surplus"], 1)
        ydb.set_wishlist_quantity(self.db, card, 4)
        self.assertIsNone(get())

    def test_reference_decks_bind_nothing(self):
        card = self.unowned_id
        ydb.add_to_collection(self.db, card, 2)
        ref = ydb.create_deck(self.db, "Meta", kind="reference")
        ydb.add_card_to_deck(self.db, ref, card, count=2)
        own = ydb.create_deck(self.db, "Eigenes")
        ydb.add_card_to_deck(self.db, own, card, count=1)
        [item] = [i for i in ydb.collection_surplus(self.db) if i["card_id"] == card]
        self.assertEqual((item["surplus"], item["decks"]), (1, [("Eigenes", 1)]))
        text = ydb.export_surplus_text(self.db)
        self.assertIn(f"1x {item['name']}", text)
        self.assertIn("Eigenes 1x", text)
        csv_lines = ydb.export_surplus_csv(self.db, keep=1).strip().splitlines()
        self.assertEqual(csv_lines[0].split(";")[0], "Übrig")
        self.assertEqual(len(csv_lines), 1 + len(ydb.collection_surplus(self.db, keep=1)))


class DeckCompareTests(CardIdsTestCase):
    def test_copy_is_identical_then_differs_per_zone(self):
        deck = self.own_deck()
        copy = ydb.duplicate_deck(self.db, deck, "Kopie")
        c = ydb.deck_compare(self.db, deck, copy)
        self.assertTrue(c["same"])
        self.assertEqual(c["other_name"], "Kopie")
        # Eine Karte der Kopie ins Side Deck: Main -1, Side +1.
        card = ydb.deck_cards(self.db, copy, "main")[0]["card_id"]
        ydb.move_deck_card(self.db, copy, card, "main", "side")
        c = ydb.deck_compare(self.db, deck, copy)
        self.assertFalse(c["same"])
        self.assertEqual([(e["card_id"], e["diff"]) for e in c["zones"]["main"]["extra"]],
                         [(card, 1)])
        self.assertEqual([(m["card_id"], m["diff"]) for m in c["zones"]["side"]["missing"]],
                         [(card, 1)])
        self.assertEqual(c["zones"]["extra"]["missing"] + c["zones"]["extra"]["extra"], [])
        # Main+Extra zusammen (Korpus-Sicht) sieht die Side-Karte als fehlend.
        d = ydb.deck_corpus_diff(self.db, deck, copy)
        self.assertEqual([e["card_id"] for e in d["extra"]], [card])

    def test_two_own_decks(self):
        a, b = self.own_deck("RDA-Mitsu"), self.own_deck("Sky Striker")
        c = ydb.deck_compare(self.db, a, b)
        for zone in ("main", "extra", "side"):
            mine = {r["card_id"]: r["quantity"] for r in ydb.deck_cards(self.db, a, zone)}
            d = c["zones"][zone]
            self.assertEqual(d["my_total"], sum(mine.values()))
            for e in d["extra"]:
                self.assertGreater(mine.get(e["card_id"], 0), e["theirs"])


if __name__ == "__main__":
    unittest.main()
