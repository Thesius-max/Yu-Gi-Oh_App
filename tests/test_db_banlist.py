"""TCG-Banliste: Speicherung, Abruf (ohne Netz), Deck-Pruefung, Was-waere-wenn."""

from __future__ import annotations

import unittest
from unittest import mock

import yugioh_db as ydb
from yugioh_db import api

from tests._support import CardIdsTestCase, api_payload_from_db


class BanlistTests(CardIdsTestCase):
    def _real_ids(self, n: int) -> list[int]:
        return [r[0] for r in self.query(
            "SELECT id FROM cards ORDER BY id LIMIT ?", (n,))]

    def _plausible(self, statuses=("Forbidden", "Limited", "Semi-Limited")):
        ids = self._real_ids(40)
        return {cid: statuses[i % len(statuses)] for i, cid in enumerate(ids)}

    def test_parse_api_cards(self):
        cards = [
            {"id": 1, "banlist_info": {"ban_tcg": "Limited", "ban_ocg": "Forbidden"}},
            {"id": 2, "banlist_info": {"ban_ocg": "Limited"}},          # nur OCG
            {"id": 3, "banlist_info": {"ban_tcg": "Unbekannt"}},
            {"id": 4},
        ]
        self.assertEqual(ydb.banlist_from_cards(cards), {1: "Limited"})
        self.assertEqual(ydb.banlist_from_cards(cards, "ocg"), {1: "Forbidden", 2: "Limited"})
        self.assertEqual([ydb.ban_limit(s) for s in (None, "Forbidden", "Limited",
                                                     "Semi-Limited")], [3, 0, 1, 2])
        self.assertEqual(ydb.ban_label("Limited"), "Limitiert (1)")
        self.assertEqual(ydb.ban_label(None), "")

    def test_refresh_replaces_and_reports_changes(self):
        self.assertIsNone(ydb.banlist_date(self.db))
        bl = self._plausible()
        bl[-4711] = "Forbidden"                                   # unbekannte Karte
        changes = ydb.refresh_banlist(self.db, bl)
        self.assertEqual(len(changes["added"]), 40)
        self.assertEqual(ydb.banlist_status(self.db),
                         {c: s for c, s in bl.items() if c > 0})
        self.assertIsNotNone(ydb.banlist_date(self.db))
        first, second = list(bl)[:2]
        bl2 = {c: s for c, s in bl.items() if c not in (second, -4711)}
        bl2[first] = "Semi-Limited" if bl[first] != "Semi-Limited" else "Limited"
        changes = ydb.refresh_banlist(self.db, bl2)
        self.assertEqual([c[0] for c in changes["changed"]], [first])
        self.assertEqual([c[0] for c in changes["removed"]], [second])
        self.assertEqual(changes["added"], [])
        # Leere/winzige Antwort: abbrechen, alte Liste bleibt.
        for bad in ({}, dict(list(bl2.items())[:5])):
            with self.assertRaises(RuntimeError):
                ydb.refresh_banlist(self.db, bad)
        self.assertEqual(ydb.banlist_status(self.db), bl2)

    def test_fetch_uses_banlist_endpoint(self):
        ids = self._real_ids(2)
        payload = {"data": [{"id": ids[0], "banlist_info": {"ban_tcg": "Forbidden"}},
                            {"id": ids[1], "banlist_info": {"ban_tcg": "Limited"}}]}
        with mock.patch.object(api, "_http_get_json", return_value=payload) as get:
            self.assertEqual(api.fetch_banlist(), {ids[0]: "Forbidden", ids[1]: "Limited"})
        self.assertIn("banlist=tcg", get.call_args[0][0])

    def test_build_database_keeps_list_from_card_data(self):
        bl = self._plausible()
        self.set_banlist(bl)
        cards, de = api_payload_from_db(self.db)
        with mock.patch.object(api, "fetch_all_cards", return_value=cards), \
             mock.patch.object(api, "fetch_all_cards_de", return_value=de), \
             mock.patch.object(api, "fetch_db_version", return_value="x"):
            ydb.build_database(self.db)
        self.assertEqual(ydb.banlist_status(self.db), bl)
        # Kartendaten ohne banlist_info (alter Stand/Fehler): Liste bleibt.
        for c in cards:
            c.pop("banlist_info", None)
        with mock.patch.object(api, "fetch_all_cards", return_value=cards), \
             mock.patch.object(api, "fetch_all_cards_de", return_value=de), \
             mock.patch.object(api, "fetch_db_version", return_value="y"):
            ydb.build_database(self.db)
        self.assertEqual(ydb.banlist_status(self.db), bl)

    def test_deck_check_is_advisory_and_counts_side(self):
        a, b, c = self.main_ids(3)
        deck = ydb.create_deck(self.db, "Ban")
        ydb.add_card_to_deck(self.db, deck, a, count=2)
        ydb.add_card_to_deck(self.db, deck, b, count=1)
        ydb.add_card_to_deck(self.db, deck, c, count=1, zone="side")
        texts = [t for _ok, t in ydb.validate_deck(self.db, deck)]
        self.assertFalse(any("Banliste" in t for t in texts))     # nie geladen: still
        self.set_banlist({a: "Limited", b: "Semi-Limited", c: "Forbidden"})
        issues = ydb.deck_banlist_issues(self.db, deck)
        self.assertEqual([(i["card_id"], i["copies"], i["limit"]) for i in issues],
                         [(c, 1, 0), (a, 2, 1)])                  # verboten zuerst
        checks = ydb.validate_deck(self.db, deck)
        name_a = self.query("SELECT COALESCE(name_de, name) FROM cards WHERE id = ?", (a,))[0][0]
        self.assertIn((False, f"{name_a}: 2 Kopien (Limitiert: 1)"), checks)
        self.assertTrue(any(not ok and "verboten (TCG)" in t for ok, t in checks))
        # Blockiert nichts: eine weitere Kopie geht trotzdem.
        ydb.add_card_to_deck(self.db, deck, b, count=2)
        self.set_banlist({})
        self.assertIn((True, "Banliste (TCG)"), ydb.validate_deck(self.db, deck))

    def test_what_if_respects_limit(self):
        deck = self.own_deck()
        cards = ydb.deck_what_if(self.db, deck)["cards"]
        single = next(c for c in cards if c["copies"] == 1 and c["plus"] is not None)
        self.set_banlist({single["card_id"]: "Limited"})
        again = {c["card_id"]: c for c in ydb.deck_what_if(self.db, deck)["cards"]}
        self.assertIsNone(again[single["card_id"]]["plus"])

    def test_list_banlist_shows_stock_and_own_decks(self):
        deck = self.own_deck()
        card = ydb.deck_cards(self.db, deck, "main")[0]["card_id"]
        ref = ydb.create_deck(self.db, "Meta", kind="reference")
        other = self.unowned_ids(1)[0]
        ydb.add_card_to_deck(self.db, ref, other, count=1)
        self.set_banlist({card: "Forbidden", other: "Limited"})
        items = {i["card_id"]: i for i in ydb.list_banlist(self.db)}
        self.assertEqual(items[card]["owned"], self.scalar(
            "SELECT COALESCE(SUM(quantity), 0) FROM collection WHERE card_id = ?", (card,)))
        self.assertIn("RDA-Mitsu", [d for d, _n in items[card]["decks"]])
        self.assertEqual(items[other]["decks"], [])                 # Referenz zaehlt nicht
        self.assertEqual([i["status"] for i in ydb.list_banlist(self.db)],
                         ["Forbidden", "Limited"])


if __name__ == "__main__":
    unittest.main()
