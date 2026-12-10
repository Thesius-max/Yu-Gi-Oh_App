"""
Datenschicht: Sammlung -- Zusammenfuehren identischer Drucke, Mengen,
Filter (Text de/en, Klasse, Attribut, Archetyp, unuebersetzt), Statistiken.
"""

from __future__ import annotations

import os
import unittest

import yugioh_db as ydb

from tests._support import CardIdsTestCase, name_order


class LegacyCollectionTests(CardIdsTestCase):
    """Aus test_yugioh_db.DbTests uebernommen."""

    def test_collection_merges_identical_prints(self):
        ydb.add_to_collection(self.db, self.main_id, 1, set_code="ABC-001")
        ydb.add_to_collection(self.db, self.main_id, 2, set_code="ABC-001")
        rows = self.query(
            "SELECT quantity FROM collection WHERE card_id=? AND set_code=?",
            (self.main_id, "ABC-001"),
        )
        self.assertEqual(len(rows), 1)       # ein Eintrag, nicht zwei
        self.assertEqual(rows[0][0], 3)      # Mengen summiert

    def test_untranslated_filter_and_count(self):
        # Eine unuebersetzte Karte aus dem echten Bestand greifen.
        row = self.query(
            "SELECT col.card_id FROM collection col "
            "JOIN cards c ON c.id = col.card_id "
            "WHERE c.name_de IS NULL LIMIT 1"
        )
        self.assertTrue(row, "Dev-DB sollte unuebersetzte Bestandskarten haben")
        card_id = row[0]["card_id"]

        before = ydb.collection_untranslated_count(self.db)
        rows = ydb.list_collection(self.db, untranslated_only=True)
        # Filter liefert ausschliesslich Karten ohne deutsche Uebersetzung.
        self.assertTrue(all(r["name_de"] is None for r in rows))
        # Zaehler == verschiedene Karten in der gefilterten Ansicht.
        self.assertEqual(before, len({r["card_id"] for r in rows}))
        self.assertIn(card_id, {r["card_id"] for r in rows})

        # Uebersetzen -> faellt aus Filter und Zaehler.
        ydb.set_card_translation(self.db, card_id, name_de="Testname DE")
        self.assertEqual(ydb.collection_untranslated_count(self.db), before - 1)
        rows2 = ydb.list_collection(self.db, untranslated_only=True)
        self.assertNotIn(card_id, {r["card_id"] for r in rows2})

    def test_collection_filter_escapes_wildcards(self):
        rows = ydb.list_collection(self.db, text="%")
        self.assertTrue(all("%" in (r["name"] + (r["name_de"] or ""))
                            for r in rows))


class CollectionEntryTests(CardIdsTestCase):
    def _entries(self, card_id):
        return self.query(
            "SELECT entry_id, quantity, set_code, edition FROM collection "
            "WHERE card_id = ? ORDER BY entry_id", (card_id,))

    def test_merge_is_null_safe(self):
        card = self.unowned_id
        first = ydb.add_to_collection(self.db, card, 1)
        second = ydb.add_to_collection(self.db, card, 2)
        self.assertEqual(first, second)
        self.assertEqual([tuple(r)[1:] for r in self._entries(card)], [(3, None, None)])

    def test_different_print_details_stay_separate(self):
        card = self.unowned_id
        ydb.add_to_collection(self.db, card, 1)
        ydb.add_to_collection(self.db, card, 1, edition="1st")
        ydb.add_to_collection(self.db, card, 1, set_code="X-1", edition="1st")
        ydb.add_to_collection(self.db, card, 1, language="DE")
        self.assertEqual(len(self._entries(card)), 4)

    def test_notes_do_not_split_prints(self):
        # Notizen sind kein Druck-Merkmal: gleicher Druck -> ein Eintrag.
        card = self.unowned_id
        ydb.add_to_collection(self.db, card, 1, notes="a")
        ydb.add_to_collection(self.db, card, 1, notes="b")
        self.assertEqual([r["quantity"] for r in self._entries(card)], [2])

    def test_set_quantity_and_remove(self):
        entry = ydb.add_to_collection(self.db, self.unowned_id, 1)
        ydb.set_collection_quantity(self.db, entry, 7)
        self.assertEqual(self._entries(self.unowned_id)[0]["quantity"], 7)
        ydb.set_collection_quantity(self.db, entry, 0)          # <= 0 loescht
        self.assertEqual(self._entries(self.unowned_id), [])
        entry = ydb.add_to_collection(self.db, self.unowned_id, 1)
        ydb.remove_collection_entry(self.db, entry)
        self.assertEqual(self._entries(self.unowned_id), [])


class CollectionStatsTests(CardIdsTestCase):
    def test_stats_of_dev_db(self):
        entries, unique, total = ydb.collection_stats(self.db)
        self.assertGreater(entries, 0, "Dev-DB braucht eine Sammlung")
        self.assertEqual(entries, self.count("collection"))
        self.assertEqual(unique, self.scalar("SELECT COUNT(DISTINCT card_id) FROM collection"))
        self.assertEqual(total, self.scalar("SELECT SUM(quantity) FROM collection"))

    def test_stats_follow_additions(self):
        before = ydb.collection_stats(self.db)
        ydb.add_to_collection(self.db, self.unowned_id, 3)
        ydb.add_to_collection(self.db, self.unowned_id, 1, set_code="Z")
        after = ydb.collection_stats(self.db)
        self.assertEqual(after, (before[0] + 2, before[1] + 1, before[2] + 4))

    def test_summary_stats_combine_both_queries(self):
        self.assertEqual(
            ydb.collection_summary_stats(self.db),
            (*ydb.collection_stats(self.db), ydb.collection_untranslated_count(self.db)),
        )

    def test_overview_aggregates_prints(self):
        ydb.add_to_collection(self.db, self.unowned_id, 1, set_code="A")
        ydb.add_to_collection(self.db, self.unowned_id, 2, set_code="B")
        rows = ydb.collection_overview(self.db)
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(by_id[self.unowned_id]["total"], 3)
        self.assertEqual(by_id[self.unowned_id]["name"], self.display_name(self.unowned_id))
        self.assertEqual(len(rows), ydb.collection_stats(self.db)[1])
        names = [r["name"] for r in rows]
        self.assertEqual(names, sorted(names, key=name_order))


class CollectionFilterTests(CardIdsTestCase):
    def test_distinct_whitelist(self):
        with self.assertRaises(ValueError):
            ydb.collection_distinct(self.db, "name; DROP TABLE cards")
        for column in ("attribute", "archetype", "race", "type"):
            values = ydb.collection_distinct(self.db, column)
            expected = sorted(r[0] for r in self.query(
                f"SELECT DISTINCT c.{column} FROM collection col "
                f"JOIN cards c ON c.id = col.card_id WHERE c.{column} IS NOT NULL"))
            self.assertEqual(values, expected, column)

    def test_category_filter(self):
        for cat, word in (("spell", "Spell"), ("trap", "Trap"), ("monster", "Monster")):
            rows = ydb.list_collection(self.db, category=cat)
            self.assertTrue(rows, cat)
            self.assertTrue(all(ydb.card_category(r["type"]) == cat for r in rows), cat)
            self.assertTrue(all(word in r["type"] for r in rows), cat)
        total = sum(len(ydb.list_collection(self.db, category=c))
                    for c in ("monster", "spell", "trap", "other"))
        self.assertEqual(total, self.count("collection"))   # Klassen zerlegen den Bestand

    def test_attribute_and_archetype_filters(self):
        attr = ydb.collection_distinct(self.db, "attribute")[0]
        rows = ydb.list_collection(self.db, attribute=attr)
        self.assertTrue(rows and all(r["attribute"] == attr for r in rows))
        arch = ydb.collection_distinct(self.db, "archetype")[0]
        rows = ydb.list_collection(self.db, archetype=arch)
        self.assertTrue(rows and all(r["archetype"] == arch for r in rows))
        both = ydb.list_collection(self.db, attribute=attr, archetype=arch)
        self.assertTrue(all(r["attribute"] == attr and r["archetype"] == arch
                            for r in both))

    def test_text_filter_matches_german_and_english(self):
        row = self.query(
            "SELECT c.id, c.name, c.name_de FROM collection col "
            "JOIN cards c ON c.id = col.card_id "
            "WHERE c.name_de IS NOT NULL AND c.name_de != c.name "
            "AND length(c.name) > 8 AND length(c.name_de) > 8 LIMIT 1")[0]
        for needle in (row["name"][2:8], row["name_de"][2:8].upper()):
            ids = {r["card_id"] for r in ydb.list_collection(self.db, text=needle)}
            self.assertIn(row["id"], ids, needle)

    def test_blank_text_means_no_filter(self):
        self.assertEqual(len(ydb.list_collection(self.db, text="   ")), self.count("collection"))

    def test_sorted_by_display_name(self):
        rows = ydb.list_collection(self.db)
        names = [r["name_de"] or r["name"] for r in rows]
        self.assertEqual(names, sorted(names, key=name_order))


class PrintTests(CardIdsTestCase):
    def test_localize_set_code(self):
        loc = ydb.localize_set_code
        self.assertEqual(loc("RA01-EN008", "DE"), "RA01-DE008")
        self.assertEqual(loc("RA01-DE008", "EN"), "RA01-EN008")
        self.assertEqual(loc("L5DD-ENC09", "DE"), "L5DD-DEC09")
        self.assertEqual(loc("PSV-E088", "DE"), "PSV-G088")         # alter EU-Code
        self.assertEqual(loc("PSV-G088", "EN"), "PSV-E088")
        self.assertEqual(loc("PSV-088", "DE"), "PSV-088")           # ohne Region
        self.assertEqual(loc("RA01-EN008", None), "RA01-EN008")
        self.assertIsNone(loc(None, "DE"))

    def test_card_set_choices(self):
        choices = ydb.card_set_choices(self.db, 14558127)
        codes = [c["code"] for c in choices]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertEqual(len(codes), self.scalar(
            "SELECT COUNT(DISTINCT set_code) FROM card_sets WHERE card_id = ?", (14558127,)))
        self.assertIn("RA01-EN008", codes)
        names = [c["name"].casefold() for c in choices]
        self.assertEqual(names, sorted(names, key=name_order))
        self.assertFalse(any("&" in c["name"] and ";" in c["name"] for c in choices))
        tricky = self.scalar("SELECT card_id FROM card_sets WHERE set_name LIKE '%&apos;%' LIMIT 1")
        if tricky is not None:                                       # alte Kartendaten
            self.assertFalse(any("&apos;" in c["name"]
                                 for c in ydb.card_set_choices(self.db, tricky)))
        self.assertEqual(ydb.card_set_choices(self.db, 999_999_999), [])

    def test_update_print_and_merge(self):
        cid = self.unowned_id
        a = ydb.add_to_collection(self.db, cid, 2, notes="Binder")
        b = ydb.add_to_collection(self.db, cid, 1, set_code="RA01-DE008", language="DE",
                                  notes="Deck-Box")
        self.assertEqual(ydb.update_collection_print(self.db, a, "LOB-DE001", "DE"), a)
        row = self.query("SELECT set_code, language, quantity FROM collection "
                         "WHERE entry_id = ?", (a,))[0]
        self.assertEqual(tuple(row), ("LOB-DE001", "DE", 2))
        kept = ydb.update_collection_print(self.db, a, " RA01-DE008 ", "DE")
        self.assertEqual(kept, b)                                    # zusammengefuehrt
        self.assertIsNone(self.scalar("SELECT 1 FROM collection WHERE entry_id = ?", (a,)))
        row = self.query("SELECT quantity, notes FROM collection WHERE entry_id = ?", (b,))[0]
        self.assertEqual(tuple(row), (3, "Deck-Box; Binder"))
        self.assertEqual(ydb.update_collection_print(self.db, b, "", ""), b)
        self.assertEqual(tuple(self.query("SELECT set_code, language FROM collection "
                                          "WHERE entry_id = ?", (b,))[0]), (None, None))
        with self.assertRaises(ValueError):
            ydb.update_collection_print(self.db, 999_999, "X", None)


class PerCardTests(CardIdsTestCase):
    def test_list_collection_cards_groups_prints(self):
        cid = self.unowned_id
        ydb.add_to_collection(self.db, cid, 2, set_code="RA01-DE008", language="DE")
        ydb.add_to_collection(self.db, cid, 1, set_code="MP22-EN257", language="EN")
        cards = ydb.list_collection_cards(self.db)
        self.assertEqual(len(cards), self.scalar(
            "SELECT COUNT(DISTINCT card_id) FROM collection"))
        card = next(c for c in cards if c["card_id"] == cid)
        self.assertEqual((card["quantity"], len(card["prints"])), (3, 2))
        self.assertEqual(ydb.prints_summary(card["prints"]),
                         "2× RA01-DE008 (DE) · 1× MP22-EN257 (EN)")
        names = [(c["name_de"] or c["name"]).casefold() for c in cards]
        self.assertEqual(sum(card["quantity"] for card in cards),
                         ydb.collection_stats(self.db)[2])
        filtered = ydb.list_collection_cards(self.db, text=self.display_name(cid))
        self.assertIn(cid, [c["card_id"] for c in filtered])
        self.assertTrue(names)

    def test_prints_summary_and_label(self):
        single = ydb.list_collection(self.db)[:1]
        self.assertEqual(ydb.prints_summary(single), "")          # nur Menge, kein Set
        cid = self.unowned_id
        e = ydb.add_to_collection(self.db, cid, 1, set_code="LOB-001", edition="1st",
                                  condition="NM", language="EN")
        row = [r for r in ydb.list_collection(self.db) if r["entry_id"] == e]
        self.assertEqual(ydb.print_label(row[0]), "LOB-001 (EN, 1st, NM)")
        self.assertEqual(ydb.prints_summary(row), "1× LOB-001 (EN, 1st, NM)")

    def test_remove_collection_card(self):
        cid = self.unowned_id
        ydb.add_to_collection(self.db, cid, 1, set_code="A")
        ydb.add_to_collection(self.db, cid, 1, set_code="B")
        other = self.count("collection") - 2
        ydb.remove_collection_card(self.db, cid)
        self.assertEqual(self.count("collection", "card_id = ?", (cid,)), 0)
        self.assertEqual(self.count("collection"), other)


class SortOrderTests(CardIdsTestCase):
    """Deutsche Sortierung: Umlaute wie Grundbuchstaben, Gross/klein egal
    (frueher byteweise: 'Übelschar' hinter 'Z')."""

    def test_collection_is_alphabetical(self):
        names = [c["name_de"] or c["name"] for c in ydb.list_collection_cards(self.db)]
        self.assertEqual(names, sorted(names, key=name_order))
        firsts = [ydb.name_sort_key(n)[:1] for n in names]
        self.assertEqual(firsts, sorted(firsts))
        # Karten mit Umlaut am Anfang stehen nicht mehr am Ende der Liste.
        last_key = ydb.name_sort_key(names[-1])
        for n in names:
            if n[:1] in "ÄÖÜ":
                self.assertLess(ydb.name_sort_key(n), last_key, n)

    def test_sort_key(self):
        key = ydb.name_sort_key
        self.assertEqual(key("Übelschar"), "ubelschar")
        self.assertEqual(key("Straße"), "strasse")
        self.assertEqual(key("Élan"), "elan")
        self.assertEqual(key(None), "")
        self.assertLess(key("Zündster"), key("Zweiköpfiger"))
        self.assertLess(key("abc"), key("ABD"))
        self.assertLess(key("Übel"), key("Vase"))


class CollectionClassTests(CardIdsTestCase):
    def test_classes_split_monsters_by_deck(self):
        main = ydb.list_collection_cards(self.db, category="main_monster")
        extra = ydb.list_collection_cards(self.db, category="extra_monster")
        monsters = ydb.list_collection_cards(self.db, category="monster")
        self.assertTrue(main and extra)
        main_ids = {c["card_id"] for c in main}
        extra_ids = {c["card_id"] for c in extra}
        self.assertEqual(main_ids | extra_ids, {c["card_id"] for c in monsters})
        self.assertFalse(main_ids & extra_ids)
        for c in main:
            self.assertEqual(c["cls"], "main_monster")
            self.assertEqual(ydb.deck_zone_for(c["frame_type"], c["type"]), "main")
        for c in extra:
            self.assertEqual(c["cls"], "extra_monster")
            self.assertEqual(ydb.deck_zone_for(c["frame_type"], c["type"]), "extra")
        by_cls = sum(len(ydb.list_collection_cards(self.db, category=c))
                     for c in ydb.COLLECTION_CLASS_ORDER)
        self.assertEqual(by_cls, len(ydb.list_collection_cards(self.db)))

    def test_ritual_is_main_and_sql_matches_python(self):
        rows = self.query(
            f"SELECT c.type, c.frame_type, {ydb.card_class_sql('c')} AS cls "
            "FROM cards c")
        for r in rows:
            self.assertEqual(r["cls"], ydb.collection_class(r["type"], r["frame_type"]),
                             (r["type"], r["frame_type"]))
        ritual = self.scalar("SELECT id FROM cards WHERE frame_type = 'ritual' LIMIT 1")
        ydb.add_to_collection(self.db, ritual, 1)
        main = {c["card_id"] for c in
                ydb.list_collection_cards(self.db, category="main_monster")}
        self.assertIn(ritual, main)

    def test_null_frame_type_falls_back_to_typeline(self):
        self.assertEqual(ydb.collection_class("XYZ Monster", None), "extra_monster")
        self.assertEqual(ydb.collection_class("Ritual Effect Monster", None),
                         "main_monster")
        self.assertEqual(ydb.collection_class("Spell Card", "spell"), "spell")
        self.assertEqual(ydb.collection_class(None, None), "other")


class CollectionSearchTests(CardIdsTestCase):
    def test_set_code_filter_keeps_all_prints_of_a_card(self):
        cid = self.unowned_id
        ydb.add_to_collection(self.db, cid, 2, set_code="ZZ99-DE001", language="DE")
        ydb.add_to_collection(self.db, cid, 3)                       # ohne Set
        for text in ("ZZ99-DE001", "zz99-de001", "ZZ99", "zz99-"):
            cards = ydb.list_collection_cards(self.db, text=text)
            self.assertEqual([c["card_id"] for c in cards], [cid], text)
            self.assertEqual(cards[0]["quantity"], 5, text)
            self.assertEqual(len(cards[0]["prints"]), 2, text)

    def test_set_prefix_from_card_data(self):
        row = self.query(
            "SELECT cs.card_id, cs.set_code FROM card_sets cs "
            "JOIN collection col ON col.card_id = cs.card_id "
            "WHERE cs.set_code LIKE '%-EN%' LIMIT 1")[0]
        prefix = row["set_code"].split("-")[0]
        found = {c["card_id"] for c in
                 ydb.list_collection_cards(self.db, text=prefix + "-")}
        self.assertIn(row["card_id"], found)
        de = ydb.localize_set_code(row["set_code"], "DE")
        found = {c["card_id"] for c in ydb.list_collection_cards(self.db, text=de)}
        self.assertIn(row["card_id"], found)

    def test_passcode_and_card_text(self):
        cid = self.scalar("SELECT card_id FROM collection LIMIT 1")
        cards = ydb.list_collection_cards(self.db, text=str(cid))
        self.assertIn(cid, [c["card_id"] for c in cards])
        word = "friedhof"
        plain = ydb.list_collection_cards(self.db, text=word)
        with_text = ydb.list_collection_cards(self.db, text=word, in_text=True)
        self.assertGreater(len(with_text), len(plain))
        with ydb._conn(self.db) as conn:
            expected = conn.execute(
                "SELECT COUNT(DISTINCT col.card_id) FROM collection col "
                "JOIN cards c ON c.id = col.card_id WHERE "
                "casefold(c.name) LIKE ? OR casefold(c.name_de) LIKE ? "
                "OR casefold(c.desc_de) LIKE ? OR casefold(c.description) LIKE ?",
                ("%" + word + "%",) * 4).fetchone()[0]
        self.assertEqual(len(with_text), expected)

    def test_word_without_digit_is_no_set_prefix(self):
        cards = ydb.list_collection_cards(self.db, text="Ash")
        self.assertTrue(all("ash" in (c["name"] + (c["name_de"] or "")).casefold()
                            for c in cards))
        self.assertTrue(ydb.is_set_code("RA01-DE008"))
        self.assertFalse(ydb.is_set_code("Ash"))


class RarityTests(CardIdsTestCase):
    def test_rarity_is_part_of_print_identity(self):
        cid = self.unowned_id
        a = ydb.add_to_collection(self.db, cid, 1, set_code="RA01-DE001",
                                  rarity="Secret Rare")
        b = ydb.add_to_collection(self.db, cid, 1, set_code="RA01-DE001",
                                  rarity="Ultra Rare")
        c = ydb.add_to_collection(self.db, cid, 2, set_code="RA01-DE001",
                                  rarity="Secret Rare")
        self.assertNotEqual(a, b)
        self.assertEqual(a, c)
        self.assertEqual(self.count("collection", "card_id = ?", (cid,)), 2)
        # Seltenheit angleichen -> Drucke werden zusammengefuehrt.
        kept = ydb.update_collection_print(self.db, b, "RA01-DE001", None,
                                           rarity="Secret Rare")
        self.assertEqual(kept, a)
        self.assertEqual(self.scalar(
            "SELECT quantity FROM collection WHERE entry_id = ?", (a,)), 4)
        # Ohne rarity-Argument bleibt die Seltenheit erhalten.
        ydb.update_collection_print(self.db, a, "RA01-DE001", "DE")
        self.assertEqual(self.scalar(
            "SELECT rarity FROM collection WHERE entry_id = ?", (a,)), "Secret Rare")

    def test_label_and_choices(self):
        cid = self.unowned_id
        e = ydb.add_to_collection(self.db, cid, 1, set_code="LOB-001", language="EN",
                                  rarity="Secret Rare", edition="1st")
        row = [r for r in ydb.list_collection(self.db) if r["entry_id"] == e]
        self.assertEqual(ydb.print_label(row[0]), "LOB-001 (EN, ScR, 1st)")
        self.assertEqual(ydb.rarity_short("Unbekannte Rare"), "Unbekannte Rare")
        row = self.query(
            "SELECT card_id, set_code FROM card_sets WHERE set_code LIKE '%-EN%' "
            "GROUP BY card_id, set_code HAVING COUNT(DISTINCT rarity) > 1 LIMIT 1")[0]
        expected = {r["rarity"] for r in self.query(
            "SELECT rarity FROM card_sets WHERE card_id = ? AND set_code = ?",
            (row["card_id"], row["set_code"]))}
        de = ydb.localize_set_code(row["set_code"], "DE")
        for code in (row["set_code"], de):
            self.assertEqual(
                set(ydb.card_set_rarities(self.db, row["card_id"], code)), expected)

    def test_migration_adds_rarity_column(self):
        with ydb._conn(self.db) as conn:
            conn.execute("ALTER TABLE collection DROP COLUMN rarity")
            conn.commit()
        ydb.ensure_schema(self.db)
        cols = {r[1] for r in self.query("PRAGMA table_info(collection)")}
        self.assertIn("rarity", cols)


class SetOverviewTests(CardIdsTestCase):
    def test_overview_counts(self):
        sets = ydb.collection_set_overview(self.db)
        self.assertTrue(sets)
        owned = {r["card_id"] for r in
                 self.query("SELECT DISTINCT card_id FROM collection")}
        s = sets[len(sets) // 2]
        in_set = {r["card_id"] for r in self.query(
            "SELECT card_id FROM card_sets WHERE set_code LIKE ?", (s["prefix"] + "-%",))}
        self.assertEqual(s["total"], len(in_set))
        self.assertEqual(s["owned"], len(in_set & owned))
        self.assertAlmostEqual(s["pct"], s["owned"] / s["total"])
        self.assertTrue(all(x["owned"] > 0 for x in sets))
        pcts = [x["pct"] for x in sets]
        self.assertEqual(pcts, sorted(pcts, reverse=True))

    def test_every_set_round_trips_to_collection_filter(self):
        """Doppelklick in der Set-Uebersicht filtert mit 'KUERZEL-': muss
        genau die 'owned' Karten liefern -- auch wenn ein Name das Kuerzel
        enthaelt ('LON-' vs. 'Babylon-…')."""
        for s in ydb.collection_set_overview(self.db):
            cards = ydb.list_collection_cards(self.db, text=s["prefix"] + "-")
            self.assertEqual(len(cards), s["owned"], s["prefix"])
        self.assertEqual(ydb.list_collection_cards(self.db, text="²"), [])

    def test_owned_print_matches_german_code(self):
        row = self.query(
            "SELECT card_id, set_code FROM card_sets "
            "WHERE set_code LIKE '%-EN%' AND card_id NOT IN "
            "(SELECT card_id FROM collection) LIMIT 1")[0]
        prefix = row["set_code"].split("-")[0].upper()
        before = {s["prefix"]: s for s in ydb.collection_set_overview(self.db)}
        ydb.add_to_collection(self.db, row["card_id"], 1, language="DE",
                              set_code=ydb.localize_set_code(row["set_code"], "DE"))
        after = {s["prefix"]: s for s in ydb.collection_set_overview(self.db)}
        old = before.get(prefix, {"owned": 0, "owned_print": 0})
        self.assertEqual(after[prefix]["owned"], old["owned"] + 1)
        self.assertEqual(after[prefix]["owned_print"], old["owned_print"] + 1)



class PrintDetailsTests(CardIdsTestCase):
    """Edition, Zustand und Notiz eines Drucks pflegen."""

    def _row(self, entry):
        return self.query("SELECT * FROM collection WHERE entry_id = ?", (entry,))[0]

    def test_edition_and_condition_are_editable_and_merge(self):
        card = self.unowned_id
        a = ydb.add_to_collection(self.db, card, 1, set_code="LOB-001", language="EN")
        b = ydb.add_to_collection(self.db, card, 2, set_code="LOB-001", language="EN",
                                  edition="1st", condition="NM", notes="Binder")
        self.assertNotEqual(a, b)
        # Edition setzen: noch kein Zwilling (Zustand fehlt) -> eigener Eintrag.
        kept = ydb.update_collection_print(self.db, a, "LOB-001", "EN", edition="1st")
        self.assertEqual(kept, a)
        self.assertEqual((self._row(a)["edition"], self._row(a)["condition"]), ("1st", None))
        # Weggelassen = unveraendert: Seltenheit/Edition bleiben stehen.
        ydb.update_collection_print(self.db, a, "LOB-001", "EN", rarity="Ultra Rare")
        self.assertEqual(self._row(a)["edition"], "1st")
        ydb.update_collection_print(self.db, a, "LOB-001", "EN", rarity=None)
        # Zustand NM -> gleicher Druck wie b -> zusammengefuehrt.
        kept = ydb.update_collection_print(self.db, a, "LOB-001", "EN", condition=" NM ")
        self.assertEqual(kept, b)
        self.assertEqual(self.count("collection", "card_id = ?", (card,)), 1)
        self.assertEqual(self._row(b)["quantity"], 3)
        # Leerer Wert = keine Angabe (NULL).
        ydb.update_collection_print(self.db, b, "LOB-001", "EN", edition="  ")
        self.assertIsNone(self._row(b)["edition"])

    def test_notes_are_set_without_merging(self):
        card = self.unowned_id
        a = ydb.add_to_collection(self.db, card, 1)
        ydb.set_collection_notes(self.db, a, "  Tausch  ")
        self.assertEqual(self._row(a)["notes"], "Tausch")
        ydb.set_collection_notes(self.db, a, "")
        self.assertIsNone(self._row(a)["notes"])

    def test_adding_same_print_keeps_both_notes(self):
        card = self.unowned_id
        a = ydb.add_to_collection(self.db, card, 1, notes="a")
        ydb.add_to_collection(self.db, card, 1, notes="b")
        ydb.add_to_collection(self.db, card, 1, notes="a")   # schon enthalten
        self.assertEqual(self._row(a)["notes"], "a; b")
        self.assertEqual(self._row(a)["quantity"], 3)

    def test_labels_show_edition_and_condition(self):
        card = self.unowned_id
        ydb.add_to_collection(self.db, card, 2, set_code="LOB-001", language="EN",
                              rarity="Ultra Rare", edition="1st", condition="NM")
        [entry] = ydb.list_collection_cards(self.db, text=str(card))[0]["prints"]
        self.assertEqual(ydb.print_label(entry), "LOB-001 (EN, UR, 1st, NM)")


class SetMissingTests(CardIdsTestCase):
    def _a_set(self):
        sets = ydb.collection_set_overview(self.db)
        partial = [s for s in sets if 0 < s["owned"] < s["total"]]
        if not partial:
            self.skipTest("kein teilweise gesammeltes Set")
        return partial[0]

    def test_missing_cards_complement_the_overview(self):
        s = self._a_set()
        missing = ydb.set_missing_cards(self.db, s["prefix"])
        self.assertEqual(len(missing), s["total"] - s["owned"])
        owned = {r[0] for r in self.query("SELECT DISTINCT card_id FROM collection")}
        self.assertFalse({c["card_id"] for c in missing} & owned)
        for c in missing:
            self.assertTrue(all(code.upper().startswith(s["prefix"] + "-")
                                for code in c["codes"]))
        # Sortiert nach Set-Nummer; Kuerzel mit/ohne '-' und klein geschrieben gleich.
        self.assertEqual([c["codes"][0] for c in missing],
                         sorted(c["codes"][0] for c in missing))
        self.assertEqual(ydb.set_missing_cards(self.db, s["prefix"].lower() + "-"), missing)
        self.assertEqual(ydb.set_missing_cards(self.db, ""), [])

    def test_adding_a_card_removes_it_from_the_list(self):
        s = self._a_set()
        first = ydb.set_missing_cards(self.db, s["prefix"])[0]
        ydb.add_to_collection(self.db, first["card_id"], 1)   # Druck egal
        after = ydb.set_missing_cards(self.db, s["prefix"])
        self.assertNotIn(first["card_id"], {c["card_id"] for c in after})

    def test_exports(self):
        s = self._a_set()
        missing = ydb.set_missing_cards(self.db, s["prefix"])
        text = ydb.export_set_missing_text(self.db, s["prefix"])
        self.assertIn(f"{s['prefix']} — {s['name']}", text)
        self.assertIn(f"{len(missing)} Karte(n) fehlen", text)
        self.assertIn(missing[0]["name"], text)
        csv_text = ydb.export_set_missing_csv(self.db, s["prefix"])
        lines = csv_text.strip().splitlines()
        self.assertEqual(lines[0].split(";")[:2], ["Set-Nummer", "Name"])
        self.assertEqual(len(lines), len(missing) + 1)


    def test_missing_rarities_follow_recorded_prints(self):
        s = self._a_set()
        prefix = s["prefix"]
        rows = self.query(
            "SELECT DISTINCT card_id, rarity FROM card_sets WHERE UPPER(set_code) LIKE ? "
            "AND COALESCE(rarity, '') != ''", (prefix + "-%",))
        self.assertEqual(s["rarity_total"], len(rows))
        before = ydb.set_missing_rarities(self.db, prefix)
        self.assertEqual(len(before), s["rarity_total"] - s["rarity_owned"])
        self.assertEqual([i["codes"][0] for i in before],
                         sorted(i["codes"][0] for i in before))
        target = before[0]
        code = target["codes"][0]
        # Druck ohne Seltenheit und Druck eines anderen Sets zaehlen nicht.
        ydb.add_to_collection(self.db, target["card_id"], 1, set_code=code)
        ydb.add_to_collection(self.db, target["card_id"], 1, set_code="ZZZZ-EN001",
                              rarity=target["rarity"])
        keys = lambda items: {(i["card_id"], i["rarity"]) for i in items}
        self.assertIn((target["card_id"], target["rarity"]),
                      keys(ydb.set_missing_rarities(self.db, prefix)))
        # DE-Druck desselben Sets in genau der Seltenheit -> erledigt.
        ydb.add_to_collection(self.db, target["card_id"], 1,
                              set_code=ydb.localize_set_code(code, "DE"),
                              language="DE", rarity=target["rarity"])
        after = ydb.set_missing_rarities(self.db, prefix)
        self.assertEqual(keys(before) - keys(after), {(target["card_id"], target["rarity"])})
        rest = [i for i in after if i["card_id"] == target["card_id"]]
        for i in rest:
            self.assertEqual(i["have"], [target["rarity"]])
            self.assertEqual(i["owned"], target["owned"] + 3)   # alle Drucke
        overview = {x["prefix"]: x for x in ydb.collection_set_overview(self.db)}[prefix]
        self.assertEqual(overview["rarity_owned"], s["rarity_owned"] + 1)
        text = ydb.export_set_missing_text(self.db, prefix, by_rarity=True)
        self.assertIn(f"{len(after)} Druck(e) fehlen", text)
        csv_lines = ydb.export_set_missing_csv(self.db, prefix, by_rarity=True).strip().splitlines()
        self.assertEqual(csv_lines[0].split(";")[4], "Seltenheit")
        self.assertEqual(len(csv_lines), len(after) + 1)
        self.assertEqual(ydb.set_missing_rarities(self.db, ""), [])


class CollectionCsvImportTests(CardIdsTestCase):
    def _stats(self):
        return [(c["card_id"], sorted((p["set_code"] or "", p["language"] or "",
                                       p["rarity"] or "", p["edition"] or "",
                                       p["condition"] or "", p["quantity"])
                                      for p in c["prints"]))
                for c in ydb.list_collection_cards(self.db)]

    def test_own_export_roundtrip_replace(self):
        card = self.unowned_id
        ydb.add_to_collection(self.db, card, 2, set_code="RA01-DE008", language="DE",
                              rarity="Secret Rare", edition="1st", condition="NM",
                              notes="Top")
        ydb.add_to_collection(self.db, card, 1)
        before = self._stats()
        report = ydb.parse_collection_csv(self.db, ydb.export_collection_csv(self.db))
        self.assertEqual((report["unknown"], report["invalid"]), ([], []))
        self.assertEqual(report["copies"], ydb.collection_stats(self.db)[2])
        ydb.import_collection_rows(self.db, report["prints"], replace=True)
        self.assertEqual(self._stats(), before)

    def test_add_mode_adds_quantities(self):
        before = ydb.collection_stats(self.db)
        report = ydb.parse_collection_csv(self.db, ydb.export_collection_csv(self.db))
        copies = ydb.import_collection_rows(self.db, report["prints"])
        after = ydb.collection_stats(self.db)
        self.assertEqual(copies, before[2])
        self.assertEqual((after[1], after[2]), (before[1], 2 * before[2]))

    def test_generic_list_with_names_and_unknown_rows(self):
        card = self.query("SELECT id, name, name_de FROM cards WHERE name_de IS NOT NULL "
                          "AND id NOT IN (SELECT card_id FROM collection) LIMIT 2")
        de, en = card[0], card[1]
        text = ("Menge,Karte,Set,Sprache,Seltenheit,Zustand\r\n"
                f"3,{de['name_de'].upper()},,,,\r\n"
                f"1x,{en['name']},LOB-EN001,Deutsch,UR,EX\r\n"
                "2,Gibt es nicht,,,,\r\n"
                f"abc,{en['name']},,,,\r\n")
        report = ydb.parse_collection_csv(self.db, text)
        self.assertEqual([n for n, _ in report["unknown"]], [4])
        self.assertEqual([n for n, _ in report["invalid"]], [5])
        p_de, p_en = report["prints"]
        self.assertEqual((p_de["card_id"], p_de["quantity"]), (de["id"], 3))
        # DE-Sprache schreibt den Set-Code um, Kuerzel wird zur Seltenheit.
        self.assertEqual((p_en["card_id"], p_en["quantity"], p_en["set_code"],
                          p_en["language"], p_en["rarity"], p_en["condition"]),
                         (en["id"], 1, "LOB-DE001", "DE", "Ultra Rare", "EX"))
        ydb.import_collection_rows(self.db, report["prints"])
        self.assertEqual(self.scalar("SELECT SUM(quantity) FROM collection WHERE card_id = ?",
                                     (de["id"],)), 3)

    def test_passcode_beats_name_and_tabs_and_bom(self):
        card = self.unowned_id
        text = "\ufeffPasscode\tName\tAnzahl\n" + f"{card}\tirgendwas\t2\n"
        report = ydb.parse_collection_csv(self.db, text.lstrip("\ufeff"))
        self.assertEqual([(p["card_id"], p["quantity"]) for p in report["prints"]],
                         [(card, 2)])

    def test_file_encodings(self):
        card = self.query("SELECT id, name_de FROM cards WHERE name_de LIKE '%ä%' "
                          "LIMIT 1")[0]
        for enc in ("utf-8-sig", "cp1252"):
            path = os.path.join(self._dir, f"liste-{enc}.csv")
            with open(path, "w", encoding=enc, newline="") as fh:
                fh.write(f"Name;Anzahl\r\n{card['name_de']};1\r\n")
            report = ydb.parse_collection_csv(self.db, ydb.read_collection_csv(path))
            self.assertEqual([p["card_id"] for p in report["prints"]], [card["id"]], enc)

    def test_rejects_files_without_card_column(self):
        with self.assertRaises(ValueError):
            ydb.parse_collection_csv(self.db, "Foo;Bar\r\n1;2\r\n")
        with self.assertRaises(ValueError):
            ydb.parse_collection_csv(self.db, "  \r\n")

    def test_prints_summary_parser(self):
        prints = ydb.parse_prints_summary(
            "2× RA01-DE008 (DE, ScR, 1st, NM) · 1× ohne Set · 1× LOB-001 (EN, Mosaic Rare)")
        self.assertEqual(
            [(p["quantity"], p["set_code"], p["language"], p["rarity"], p["edition"],
              p["condition"]) for p in prints],
            [(2, "RA01-DE008", "DE", "Secret Rare", "1st", "NM"),
             (1, None, None, None, None, None),
             (1, "LOB-001", "EN", "Mosaic Rare", None, None)])
        self.assertIsNone(ydb.parse_prints_summary("irgendein Text"))

    def test_import_is_atomic(self):
        before = ydb.collection_stats(self.db)
        bad = [{"card_id": self.unowned_id, "quantity": 1},
               {"card_id": self.unowned_id, "quantity": "x"}]
        with self.assertRaises(ValueError):
            ydb.import_collection_rows(self.db, bad, replace=True)
        self.assertEqual(ydb.collection_stats(self.db), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
