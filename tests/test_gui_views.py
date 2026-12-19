"""
Offscreen-Tests der Tab-Views (DeckView, CollectionView, ComboView):
Aktionen wirken auf die DB, Auswahl/Listen bleiben konsistent, modale
Dialoge laufen ueber die UiStubs aus tests/_support.py. Gegen eine
Temp-Kopie der Dev-DB, ohne Netz.

    python -m unittest tests.test_gui_views
"""

from __future__ import annotations

import os
import random
import unittest

import yugioh_db as ydb

from tests._support import HAS_QT, QtTestCase, write_simple_pdf

if HAS_QT:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton, QSpinBox

    from yugioh_gui.collection import CollectionView
    from yugioh_gui.combos import ComboView
    from yugioh_gui.deck import DeckView
    from yugioh_gui.repository import CardRepository

UR = 0x0100  # Qt.ItemDataRole.UserRole


class _ViewTestCase(QtTestCase):
    def setUp(self):
        super().setUp()
        self.repo = CardRepository(self.db)

    @staticmethod
    def texts(listw):
        return [listw.item(i).text() for i in range(listw.count())]

    @staticmethod
    def select(listw, data):
        for i in range(listw.count()):
            if listw.item(i).data(UR) == data:
                listw.setCurrentRow(i)
                return listw.item(i)
        raise AssertionError(f"{data} nicht in der Liste")


# ---------------------------------------------------------------------------
# Aus test_gui.py uebernommen
# ---------------------------------------------------------------------------

class LegacyGuiTests(_ViewTestCase):
    def _main_card(self, n: int = 1) -> list[int]:
        return [r[0] for r in self.query(
            "SELECT id FROM cards WHERE frame_type = 'effect' LIMIT ?", (n,))]

    def test_deck_selection_survives_quantity_change(self):
        cid = self._main_card()[0]
        deck = ydb.create_deck(self.db, "AAA Test")
        ydb.add_card_to_deck(self.db, deck, cid, count=1)
        view = self.track(DeckView(self.repo))
        view.deck_cb.setCurrentIndex(view.deck_cb.findData(deck))
        panel = view.panels["main"]
        row = next(i for i in range(panel.list.count())
                   if panel.list.item(i).data(0x0100) == cid)
        panel.list.setCurrentRow(row)
        view.adjust("main", +1)
        self.assertEqual(panel.selected_card_id(), cid)
        view.adjust("main", +1)          # zweiter Klick wirkt ohne Neu-Anwahl
        self.assertEqual(ydb.deck_counts(self.db, deck)["main"], 3)

    def test_collection_header_and_summary_follow_quantity_edit(self):
        view = self.track(CollectionView(self.repo))
        view.refresh()
        view.filter_cat.setCurrentIndex(view.filter_cat.findData("monster"))
        view._apply_filters()
        header = view.table.item(0, 0)
        count = int(header.text().rsplit("(", 1)[1].rstrip(")"))
        qty = view.table.item(1, 1)
        old = int(qty.data(Qt.ItemDataRole.EditRole))
        qty.setData(Qt.ItemDataRole.EditRole, old + 5)   # loest itemChanged aus
        self.assertTrue(header.text().endswith(f"({count + 5})"))
        self.assertIn("Filter:", view.summary.text())

    def test_variant_label_keeps_indent_after_autosave(self):
        main = ydb.create_combo(self.db, "Haupt")
        var = ydb.create_combo(self.db, "Var")
        ydb.set_combo_parent(self.db, var, main)
        view = self.track(ComboView(self.repo))
        view.refresh()
        self.assertTrue(view._select_combo(var))
        view.name_edit.setText("Var2")
        view.flush_pending()
        texts = [view.combo_list.item(i).text()
                 for i in range(view.combo_list.count())]
        self.assertIn("    ↳ Var2", texts)

    def test_combo_list_shows_coverage_and_variants(self):
        main = ydb.create_combo(self.db, "Haupt")
        ydb.add_combo_card(self.db, main, self._main_card()[0], 1)
        var = ydb.create_combo(self.db, "Var")
        ydb.set_combo_parent(self.db, var, main)
        view = self.track(ComboView(self.repo))
        view.refresh()
        texts = [view.combo_list.item(i).text()
                 for i in range(view.combo_list.count())]
        cov = ydb.combo_coverage_collection(self.db, main)
        expected = view._combo_label(ydb.get_combo(self.db, main), cov)
        self.assertEqual(texts, [expected, "    ↳ Var"])


# ---------------------------------------------------------------------------
# DeckView
# ---------------------------------------------------------------------------

class DeckViewTests(_ViewTestCase):
    def _view(self, deck=None):
        view = self.track(DeckView(self.repo))
        if deck is not None:
            view.select_deck(deck)
        return view

    def test_banlist_marks_and_status(self):
        deck = self.own_deck()
        main = ydb.deck_cards(self.db, deck, "main")
        card = main[0]["card_id"]
        self.set_banlist({card: "Forbidden"})
        view = self._view(deck)
        item = next(view.panels["main"].list.item(i)
                    for i in range(view.panels["main"].list.count())
                    if view.panels["main"].list.item(i).data(Qt.ItemDataRole.UserRole) == card)
        self.assertIn(ydb.BAN_MARK["Forbidden"], item.text())
        self.assertIn("TCG-Banliste: Verboten (0)", item.toolTip())
        self.assertIn(f"✗ {main[0]['name']}: verboten (TCG)", view.status.text())

    def test_banlist_dialog(self):
        from yugioh_gui.deck_dialogs import BanlistDialog
        dlg = self.track(BanlistDialog(self.repo))
        self.assertEqual(dlg.table.rowCount(), 0)
        self.assertIn("Noch keine Banliste", dlg.info.text())
        self.assertFalse(dlg.update_btn.isEnabled())               # ohne Callback
        deck = self.own_deck()
        in_deck = ydb.deck_cards(self.db, deck, "main")[0]["card_id"]
        other = self.unowned_ids(1)[0]
        self.set_banlist({in_deck: "Limited", other: "Forbidden"})
        calls = []
        dlg = self.track(BanlistDialog(self.repo, on_update=lambda: calls.append(1)))
        self.assertEqual(dlg.visible_ids(), [other, in_deck])       # verboten zuerst
        self.assertIn("Stand: abgerufen am", dlg.info.text())
        dlg.status_cb.setCurrentIndex(dlg.status_cb.findData("decks"))
        self.assertEqual(dlg.visible_ids(), [in_deck])
        dlg.status_cb.setCurrentIndex(dlg.status_cb.findData("Forbidden"))
        self.assertEqual(dlg.visible_ids(), [other])
        dlg.status_cb.setCurrentIndex(0)
        name = dlg.table.item(1, 1).text()
        dlg.filter.setText(name[:6].upper())
        self.assertIn(in_deck, dlg.visible_ids())
        dlg.update_btn.click()
        self.assertEqual(calls, [1])

    def test_empty_views_show_hints(self):
        deck = ydb.create_deck(self.db, "AAA Leer")
        view = self._view(deck)
        for zone, panel in view.panels.items():
            self.assertEqual(panel.list.count(), 0)
            self.assertTrue(panel.list.hint(), zone)
        self.assertIn("„+ Karte hinzufügen“", view.panels["main"].list.hint())
        self.assertIn("Side Deck", view.panels["side"].list.hint())
        self.assertIn("Keine Kombo zu diesem Deck", view.combo_list.hint())
        self.assertIn("Wähle oben eine Kombo", view.combo_pieces.hint())

    def test_initial_deck_and_status(self):
        view = self._view()
        own = [d["name"] for d in ydb.list_decks(self.db)]       # ohne Korpus
        self.assertEqual([view.deck_cb.itemText(i) for i in range(view.deck_cb.count())], own)
        self.assertEqual(view.deck_cb.currentText(), own[0])       # erstes nach Name
        status = view.status.text()
        for ok, text in ydb.validate_deck(self.db, view.deck_id):
            self.assertIn(("✓ " if ok else "✗ ") + text, status)
        missing = sum(a["missing"] for a in ydb.deck_availability(self.db, view.deck_id))
        self.assertIn(f"Bestand: {missing} Kopie(n) fehlen" if missing else "✓ Bestand gedeckt",
                      status)
        main = ydb.deck_counts(self.db, view.deck_id)["main"]
        self.assertEqual(view.panels["main"].title(), f"Main Deck  ({main})")

    def test_main_zone_grouped_by_category(self):
        view = self._view(self.own_deck())
        headers = [t for t in self.texts(view.panels["main"].list) if t.startswith("— ")]
        self.assertTrue(headers[0].startswith("— Monster ("))
        total = sum(int(h.rsplit("(", 1)[1].split(")")[0]) for h in headers)
        self.assertEqual(total, ydb.deck_counts(self.db, view.deck_id)["main"])
        self.assertFalse(any(t.startswith("— ") for t in self.texts(view.panels["extra"].list)))

    def test_shortage_marker(self):
        cid = self.unowned_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Mangel")
        ydb.add_card_to_deck(self.db, deck, cid, count=2)
        view = self._view(deck)
        item = self.select(view.panels["main"].list, cid)
        self.assertTrue(item.text().endswith("⚠ fehlt 2"))
        self.assertIn("2 Kopie(n) fehlen", item.toolTip())
        self.assertIn("✗ Bestand: 2 Kopie(n) fehlen (1 Karten)", view.status.text())

    def test_new_and_delete_deck(self):
        view = self._view()
        n_decks = view.deck_cb.count()
        self.ui.texts.append(("  Neues Deck  ", True))
        view._new_deck()
        self.assertEqual(view.deck_cb.currentText(), "Neues Deck")
        new_id = view.deck_id
        self.ui.texts.append(("", True))                      # leerer Name: nichts
        view._new_deck()
        self.assertEqual(view.deck_cb.count(), n_decks + 1)
        self.ui.question = QMessageBox.StandardButton.No
        view._delete_deck()
        self.assertIn(new_id, [d["deck_id"] for d in ydb.list_decks(self.db)])
        self.ui.question = QMessageBox.StandardButton.Yes
        view._delete_deck()
        self.assertNotIn(new_id, [d["deck_id"] for d in ydb.list_decks(self.db)])
        self.assertEqual(view.deck_cb.count(), n_decks)

    def test_zone_actions(self):
        a = self.main_ids(1)[0]
        e = self.extra_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Zonen")
        ydb.add_card_to_deck(self.db, deck, a, count=2)
        ydb.add_card_to_deck(self.db, deck, e)
        view = self._view(deck)
        self.select(view.panels["main"].list, a)
        view.move("main", "side")
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 1, "extra": 1, "side": 1})
        self.select(view.panels["side"].list, a)
        view.move_from_side()
        self.select(view.panels["extra"].list, e)
        view.move("extra", "side")
        self.select(view.panels["side"].list, e)
        view.move_from_side()                          # zurueck ins Extra, nicht Main
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 2, "extra": 1, "side": 0})
        self.select(view.panels["main"].list, a)
        view.adjust("main", -1)
        view.remove("extra")                            # ohne Auswahl: nichts
        self.assertEqual(ydb.deck_counts(self.db, deck)["extra"], 1)
        self.select(view.panels["extra"].list, e)
        view.remove("extra")
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 1, "extra": 0, "side": 0})
        view.panels["main"].list.setCurrentRow(0)       # Kopfzeile: keine Karte
        view.adjust("main", +1)
        self.assertEqual(ydb.deck_counts(self.db, deck)["main"], 1)

    def test_shared_card_bar_follows_active_zone(self):
        a = self.main_ids(1)[0]
        e = self.extra_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Leiste")
        ydb.add_card_to_deck(self.db, deck, a, count=2)
        ydb.add_card_to_deck(self.db, deck, e)
        view = self._view(deck)
        bar = (view.minus_btn, view.plus_btn, view.remove_btn, view.move_btn)
        # Ohne Auswahl: Kartenknoepfe aus, keine Leisten mehr in den Zonen.
        self.assertIsNone(view.selected_zone())
        self.assertFalse(any(b.isEnabled() for b in bar))
        for panel in view.panels.values():
            self.assertEqual(panel.findChildren(QPushButton), [])
        self.select(view.panels["main"].list, a)
        self.assertEqual(view.selected_zone(), "main")
        self.assertTrue(all(b.isEnabled() for b in bar))
        # Auswahl im Extra Deck hebt die im Main Deck auf.
        self.select(view.panels["extra"].list, e)
        self.assertEqual(view.selected_zone(), "extra")
        self.assertIsNone(view.panels["main"].selected_card_id())
        view.plus_btn.click()                       # Extra-Karte: 3er-Regel o. Ae.
        view.move_btn.click()                       # Extra -> Side
        self.assertEqual(ydb.deck_counts(self.db, deck)["side"], 1)
        # Kopfzeile ist keine Karte; Side-Karte anwaehlen -> "→ Deck".
        self.select(view.panels["side"].list, e)
        self.assertEqual(view.move_btn.text(), "\u2192 Deck")
        view.move_btn.click()
        self.assertEqual(ydb.deck_counts(self.db, deck)["side"], 0)
        self.select(view.panels["main"].list, a)
        self.assertEqual(view.move_btn.text(), "\u2192 Side")
        view.minus_btn.click()
        self.assertEqual(view.selected_zone(), "main")        # Auswahl bleibt
        view.remove_btn.click()
        self.assertEqual(ydb.deck_counts(self.db, deck)["main"], 0)
        self.assertIsNone(view.selected_zone())               # Karte ist weg
        self.assertFalse(view.remove_btn.isEnabled())

    # -- Ziehen & Ablegen, Rechtsklick (U2) --------------------------------

    def _drop(self, view, card_id, from_zone, to_zone, shift=False):
        """Echtes QDropEvent auf die Zielliste (wie beim Loslassen)."""
        from PySide6.QtCore import QMimeData, QPointF
        from PySide6.QtGui import QDropEvent
        from yugioh_gui.deck import DECK_CARD_MIME
        mime = QMimeData()
        mime.setData(DECK_CARD_MIME, f"{from_zone}:{card_id}".encode())
        mods = (Qt.KeyboardModifier.ShiftModifier if shift
                else Qt.KeyboardModifier.NoModifier)
        target = view.panels[to_zone].list
        event = QDropEvent(QPointF(5, 5), Qt.DropAction.MoveAction, mime,
                           Qt.MouseButton.LeftButton, mods)
        target.dropEvent(event)
        return event.isAccepted()

    def test_drop_target_rules(self):
        from yugioh_gui.deck import drop_target_ok
        self.assertTrue(drop_target_ok("main", "main", "side"))
        self.assertTrue(drop_target_ok("extra", "extra", "side"))
        self.assertTrue(drop_target_ok("extra", "side", "extra"))
        self.assertFalse(drop_target_ok("extra", "side", "main"))
        self.assertFalse(drop_target_ok("main", "main", "extra"))
        self.assertFalse(drop_target_ok("main", "main", "main"))

    def test_drag_and_drop_between_zones(self):
        a = self.main_ids(1)[0]
        e = self.extra_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Ziehen")
        ydb.add_card_to_deck(self.db, deck, a, count=3)
        ydb.add_card_to_deck(self.db, deck, e, count=1)
        view = self._view(deck)
        # Main -> Side: eine Kopie, Ziel ist danach gewaehlt.
        self.assertTrue(self._drop(view, a, "main", "side"))
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 2, "extra": 1, "side": 1})
        self.assertEqual(view.selected_zone(), "side")
        self.assertEqual(view.panels["side"].selected_card_id(), a)
        # Mit Umschalt alle restlichen Kopien.
        self.assertTrue(self._drop(view, a, "main", "side", shift=True))
        self.assertEqual(ydb.deck_counts(self.db, deck)["main"], 0)
        # Extra-Monster darf nicht ins Main, Main-Karte nicht ins Extra.
        self.assertFalse(self._drop(view, e, "extra", "main"))
        self.assertFalse(self._drop(view, a, "side", "extra"))
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 0, "extra": 1, "side": 3})
        # Side -> natuerliche Zone geht.
        self.assertTrue(self._drop(view, a, "side", "main"))
        self.assertEqual(ydb.deck_counts(self.db, deck)["main"], 1)
        # Kopf-/Fremddaten werden ignoriert.
        from PySide6.QtCore import QMimeData
        bad = QMimeData()
        bad.setText("hallo")
        self.assertIsNone(view.panels["main"].list.parse(bad))
        # Drag-Daten der gewaehlten Karte.
        self.select(view.panels["main"].list, a)
        payload = view.panels["main"].list.drag_payload()
        self.assertEqual(view.panels["main"].list.parse(payload), ("main", a))

    def test_zone_context_menu_uses_bar_actions(self):
        a = self.main_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Menü")
        ydb.add_card_to_deck(self.db, deck, a, count=2)
        view = self._view(deck)
        view.resize(1000, 700)
        view.show()
        QApplication.processEvents()
        panel = view.panels["main"]
        row = next(i for i in range(panel.list.count())
                   if panel.list.item(i).data(UR) == a)
        pos = panel.list.visualItemRect(panel.list.item(row)).center()
        menu = self.track(panel.context_menu_at(pos))
        self.assertEqual(view.selected_zone(), "main")
        texts = [act.text() for act in menu.actions() if act.text()]
        self.assertEqual(texts, ["+1", "\u22121", "\u2192 Side", "Entfernen", "Details…"])
        # Dieselben QAction-Objekte wie die Knopfleiste.
        self.assertIs(menu.actions()[0], view.card_actions["plus"])
        menu.actions()[2].trigger()                              # → Side
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 1, "extra": 0, "side": 1})
        # Leerraum/Kopfzeile: kein Menue.
        header = next(i for i in range(panel.list.count())
                      if panel.list.item(i).data(UR) is None)
        hpos = panel.list.visualItemRect(panel.list.item(header)).center()
        self.assertIsNone(panel.context_menu_at(hpos))

    def test_ctrl_click_adds_to_side(self):
        from unittest import mock
        a = self.main_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Strg")
        view = self._view(deck)

        def pick(dlg):
            dlg.search_box.setText(self.display_name(a))
            self.select(dlg.list, a)
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["CardSearchDialog"] = pick
        with mock.patch.object(QApplication, "keyboardModifiers",
                               staticmethod(lambda: Qt.KeyboardModifier.ControlModifier)):
            view.add_btn.click()
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 0, "extra": 0, "side": 1})
        view.add_btn.click()
        self.assertEqual(ydb.deck_counts(self.db, deck)["main"], 1)

    def test_add_button_sorts_into_main_or_extra(self):
        e = self.extra_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Auto")
        view = self._view(deck)

        def pick(dlg):
            dlg.search_box.setText(self.display_name(e))
            self.select(dlg.list, e)
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["CardSearchDialog"] = pick
        add = [b for b in view.findChildren(QPushButton) if b.text() == "+ Karte hinzufügen"]
        self.assertEqual(len(add), 1)
        add[0].click()
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 0, "extra": 1, "side": 0})

    def test_empty_side_deck_is_narrow_and_delete_key_removes(self):
        a = self.main_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Schmal")
        ydb.add_card_to_deck(self.db, deck, a)
        view = self._view(deck)
        side = view.panels["side"]
        self.assertEqual(view._zones_layout.stretch(view._zones_layout.indexOf(side)), 1)
        self.select(view.panels["main"].list, a)
        view.move_btn.click()
        self.assertEqual(view._zones_layout.stretch(view._zones_layout.indexOf(side)), 2)
        # Entf auf der Side-Liste entfernt die gewaehlte Karte.
        self.select(side.list, a)
        self.assertEqual(side.delete_shortcut.context(), Qt.ShortcutContext.WidgetShortcut)
        side.delete_shortcut.activated.emit()
        self.assertEqual(ydb.deck_counts(self.db, deck)["side"], 0)

    def test_deck_menus(self):
        view = self._view()
        menus = {btn.text(): [a.text() for a in btn.menu().actions() if a.text()]
                 for btn in (view.deck_menu_btn, view.tools_menu_btn)}
        self.assertEqual(menus, {
            "Deck ▾": ["Umbenennen…", "Kopieren…", "Importieren…", "Exportieren…",
                       "Kombo-Linien exportieren…", "Deck löschen…"],
            "Werkzeuge ▾": ["Korpus…", "Vergleich…", "Einkaufsliste…",
                            "Fehlende Karten auf die Wunschliste",
                            "Deck-Statistik…", "Small-World-Brücken…",
                            "Aufdecken- & Verbannen-Rechner…"],
        })

    def _tool(self, view, text):
        action = next(a for a in view.tools_menu_btn.menu().actions()
                      if a.text() == text)
        action.trigger()

    def test_small_world_dialog(self):
        deck = self.own_deck()
        view = self._view(deck)
        seen = {}

        def handle(dlg):
            cands = ydb.small_world_candidates(self.db, deck)
            self.assertEqual(dlg.hand_cb.count(), len(cands))
            # Ein Paar mit Bruecken suchen (aus der Kopie abgeleitet).
            for hand, target in ((a, b) for a in cands for b in cands if a != b):
                res = ydb.small_world_bridges(
                    self.db, hand["card_id"], target["card_id"], deck)
                if res["bridges"]:
                    break
            dlg.set_card(dlg.hand_cb, hand["card_id"])
            dlg.set_card(dlg.target_cb, target["card_id"])
            seen["deck"] = [dlg.list.item(i).data(UR) for i in range(dlg.list.count())]
            self.assertEqual(seen["deck"], [b["card_id"] for b in res["bridges"]])
            first = dlg.list.item(0).text()
            self.assertIn("Hand ↔", first)
            self.assertIn("× im Deck", first)
            dlg.deck_only.setChecked(False)
            self.assertGreaterEqual(dlg.list.count(), len(seen["deck"]))
            # Ungeeignete Zielkarte (Extra Deck) per Suche: Hinweis statt Liste.
            self.ui.dialogs["CardSearchDialog"] = lambda d: QDialog.DialogCode.Accepted
            extra = self.extra_ids(1)[0]
            from unittest import mock
            with mock.patch("yugioh_gui.carddetail.CardSearchDialog.chosen_card_id",
                            lambda _s: extra):
                dlg._search_into(dlg.target_cb, "Ziel")
            self.assertEqual(dlg.target_cb.currentData(), extra)
            self.assertEqual(dlg.list.count(), 0)
            self.assertIn("Zielkarte", dlg.list.hint())
            # Doppelklick zeigt das Detail-Pop-up (kein Sprung aus dem Dialog).
            dlg.show_card(hand["card_id"])
            self.assertEqual(dlg._detail.current_id, hand["card_id"])
            dlg._detail.close()
            return QDialog.DialogCode.Accepted

        self.ui.dialogs["SmallWorldDialog"] = handle
        self._tool(view, "Small-World-Brücken…")
        self.assertTrue(seen["deck"])

    def test_deck_stats_dialog(self):
        deck = self.own_deck()
        view = self._view(deck)
        seen = {}

        def handle(dlg):
            comp = ydb.deck_composition(self.db, deck)
            cats = dict(dlg.charts["categories"].rows())
            self.assertEqual(sum(cats.values()), comp["total"])
            self.assertIn(f"<b>{comp['total']}</b>", dlg.summary.text())
            dlg.zone_cb.setCurrentIndex(dlg.zone_cb.findText("Extra Deck"))
            self.assertEqual(dlg.charts["levels"].rows(), [])
            self.assertEqual(sum(n for _, n in dlg.charts["extra_kinds"].rows()),
                             ydb.deck_counts(self.db, deck)["extra"])
            dlg.zone_cb.setCurrentIndex(dlg.zone_cb.findText("Side Deck"))
            seen["side"] = dlg.summary.text()
            dlg.resize(500, 400)
            dlg.grab()                    # malt die Balken einmal (QPainter)
            return QDialog.DialogCode.Accepted

        self.ui.dialogs["DeckStatsDialog"] = handle
        self._tool(view, "Deck-Statistik…")
        self.assertIn("side", seen)

    def test_draw_calc_dialog(self):
        deck = self.own_deck()
        view = self._view(deck)
        seen = {}

        def handle(dlg):
            size = ydb.deck_counts(self.db, deck)["main"]
            self.assertEqual(dlg.n_deck.value(), size)
            self.assertEqual(dlg.m.value(), 0)
            first = dlg.cards.item(0)
            first.setCheckState(Qt.CheckState.Checked)
            copies = first.data(UR)
            self.assertEqual(dlg.m.value(), copies)
            dlg.n_seen.setValue(6)
            dlg.k.setValue(1)
            p = ydb.hypergeom_at_least(size, copies, 6)
            from yugioh_gui.labels import pct
            self.assertIn(pct(p), dlg.reveal_result.text())
            dlg.b.setValue(10)
            self.assertIn(pct(ydb.prob_keep_after_banish(size, copies, 10)),
                          dlg.banish_result.text())
            dlg.n_seen.setValue(size + 1)
            seen["warn"] = dlg.reveal_result.text()
            return QDialog.DialogCode.Accepted

        self.ui.dialogs["DrawCalcDialog"] = handle
        self._tool(view, "Aufdecken- & Verbannen-Rechner…")
        self.assertIn("Prüfe die Werte", seen["warn"])

    def test_wish_shortages_and_star(self):
        a, b = self.unowned_ids(2)
        deck = ydb.create_deck(self.db, "AAA Wunsch")
        ydb.add_card_to_deck(self.db, deck, a, count=2)
        ydb.add_card_to_deck(self.db, deck, b, count=1)
        ydb.add_to_collection(self.db, b, 1)            # b ist gedeckt
        view = self._view(deck)
        texts = lambda: [view.panels["main"].list.item(i).text()
                         for i in range(view.panels["main"].list.count())]
        self.assertFalse(any("★" in t for t in texts()))
        view._wish_shortages()
        self.assertEqual(ydb.wishlist_card_ids(self.db), {a: 2})
        star = [t for t in texts() if "★" in t]
        self.assertEqual(len(star), 1)
        self.assertIn("⚠ fehlt 2", star[0])
        view._wish_shortages()                           # zweimal: nichts Neues
        self.assertEqual(ydb.wishlist_card_ids(self.db), {a: 2})

    def test_shopping_list_bought(self):
        from yugioh_gui.deck_dialogs import ShoppingListDialog
        a, b = self.unowned_ids(2)
        ydb.add_to_wishlist(self.db, a, 2)
        ydb.add_to_wishlist(self.db, b, 1)
        dlg = self.track(ShoppingListDialog(self.repo))
        rows = {dlg.table.item(r, 0).data(Qt.ItemDataRole.UserRole): r
                for r in range(dlg.table.rowCount())}
        self.assertFalse(dlg.bought_btn.isEnabled())
        dlg.table.selectRow(rows[a])
        self.assertTrue(dlg.bought_btn.isEnabled())
        self.ui.question = QMessageBox.StandardButton.No   # Abbruch
        self.assertEqual(dlg.mark_bought(), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM collection WHERE card_id = ?", (a,)), 0)
        self.ui.question = QMessageBox.StandardButton.Yes
        self.assertEqual(dlg.mark_bought(), 1)
        self.assertEqual(self.scalar(
            "SELECT SUM(quantity) FROM collection WHERE card_id = ? AND set_code IS NULL", (a,)), 2)
        ids = {dlg.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
               for r in range(dlg.table.rowCount())}
        self.assertNotIn(a, ids)                         # Wunsch erfuellt -> weg
        self.assertIn(b, ids)
        self.assertEqual(dlg.bought, 1)
        self.assertIn("„", self.ui.messages[-1][2])

    def test_rename_and_copy_deck(self):
        deck = ydb.create_deck(self.db, "AAA Alt")
        view = self._view(deck)
        self.ui.texts.append(("AAA Neu", True))
        view._rename_deck()
        self.assertEqual((view.deck_id, view.deck_cb.currentText()), (deck, "AAA Neu"))
        self.ui.texts.append(("", False))                 # Abbruch: nichts passiert
        view._copy_deck()
        n_decks = len(ydb.list_decks(self.db))
        cid = self.main_ids(1)[0]
        ydb.add_card_to_deck(self.db, deck, cid, count=2)
        self.ui.texts.append(("AAA Kopie", True))
        view._copy_deck()
        self.assertEqual(len(ydb.list_decks(self.db)), n_decks + 1)
        self.assertNotEqual(view.deck_id, deck)
        self.assertEqual(view.deck_cb.currentText(), "AAA Kopie")
        self.assertEqual(ydb.deck_counts(self.db, view.deck_id)["main"], 2)

    def test_notes_save_automatically_per_deck(self):
        a = ydb.create_deck(self.db, "AAA Eins")
        b = ydb.create_deck(self.db, "AAA Zwei")
        view = self._view(a)
        view.notes_edit.setPlainText("Notiz für Eins")
        self.assertTrue(view._notes_timer.isActive())
        view.select_deck(b)                      # Deckwechsel schreibt sofort
        self.assertEqual(ydb.deck_notes(self.db, a), "Notiz für Eins")
        self.assertEqual(view.notes_edit.toPlainText(), "")
        view.notes_edit.setPlainText("Zwei")
        view.flush_pending()
        self.assertEqual(ydb.deck_notes(self.db, b), "Zwei")
        self.assertEqual(ydb.deck_notes(self.db, a), "Notiz für Eins")
        view.select_deck(a)
        self.assertEqual(view.notes_edit.toPlainText(), "Notiz für Eins")
        view.refresh()                           # Refresh ohne Aenderung schreibt nichts
        self.assertFalse(view._notes_dirty)

    def test_side_plan_dialog_saves_and_lists_warnings(self):
        deck = ydb.create_deck(self.db, "AAA Side")
        main, side = self.main_ids(2)
        ydb.add_card_to_deck(self.db, deck, main, count=3)
        ydb.add_card_to_deck(self.db, deck, side, zone="side", count=2)
        view = self._view(deck)
        self.assertIn("Noch keine Side-Pläne", view.plan_list.hint())
        self.assertFalse(view.plan_edit_btn.isEnabled())
        seen = {}

        def fill(dlg):
            dlg.name_edit.setText("Gegen X")
            dlg.spin_for("in", side).setValue(2)
            dlg.spin_for("out", main).setValue(1)
            seen["summary"] = dlg.summary.text()
            self.assertIsNone(dlg.spin_for("in", main))          # nur Side-Karten
            self.assertEqual(dlg.spin_for("out", main).maximum(), 3)
            dlg._save()
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["SidePlanDialog"] = fill
        view.plan_new_btn.click()
        self.assertIn("Rein 2 · Raus 1", seen["summary"])
        self.assertIn("Rein 2 ≠ Raus 1", seen["summary"])
        plans = ydb.list_side_plans(self.db, deck)
        self.assertEqual([(p["name"], p["n_in"], p["n_out"]) for p in plans],
                         [("Gegen X", 2, 1)])
        item = view.plan_list.item(0)
        self.assertTrue(item.text().startswith("⚠ Gegen X  ·  +2 / −1"))
        self.assertIn("Rein 2 ≠ Raus 1", item.toolTip())
        self.assertEqual(view.plan_list.currentItem(), item)       # neu = gewaehlt

        def balance(dlg):
            self.assertEqual(dlg.name_edit.text(), "Gegen X")
            self.assertEqual(dlg.spin_for("in", side).value(), 2)
            dlg.spin_for("out", main).setValue(2)
            self.assertNotIn("≠", dlg.summary.text())          # rein = raus
            self.assertIn("Main nach dem Siden: 3 (40-60)", dlg.summary.text())
            dlg._save()
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["SidePlanDialog"] = balance
        view.plan_edit_btn.click()
        self.assertEqual(view.plan_list.item(0).text(), "⚠ Gegen X  ·  +2 / −2")
        self.ui.question = QMessageBox.StandardButton.Yes
        view.plan_del_btn.click()
        self.assertEqual(ydb.list_side_plans(self.db, deck), [])
        self.assertIn("Side-Plan „Gegen X“ löschen?", self.ui.last_text())

    def test_starthand_statistics_dialog(self):
        deck = self.own_deck()
        mains = [c["card_id"] for c in ydb.deck_main_cards(self.db, deck)]
        view = self._view(deck)
        seen = {}

        def read(dlg):
            seen["summary"] = dlg.summary.text()
            seen["rows"] = dlg.lines_table.rowCount()
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["StarthandStatsDialog"] = read
        view.sim_stats_btn.click()
        self.assertIn("Stufe im Kombos-Tab Bausteine", seen["summary"])   # ohne Rollen
        self.seed_combo("Linie", {mains[0]: "starter", mains[1]: "starter"})
        view.sim_stats_btn.click()
        self.assertIn("Mindestens eine Linie startbar", seen["summary"])
        self.assertEqual(seen["rows"], 1)

    def test_add_card_from_outside(self):
        cid, other = self.main_ids(2)
        view = self._view()
        for _ in range(3):
            self.assertEqual(view.add_card(cid), (1, ""))
        self.assertEqual(view.add_card(cid), (0, "Maximal 3 Kopien je Karte erreicht."))
        self.assertEqual(view.add_card(other, to_side=True), (1, ""))
        self.assertEqual(ydb.deck_counts(self.db, view.deck_id)["side"], 1)

    def test_add_card_without_deck(self):
        for d in ydb.list_decks(self.db):
            ydb.delete_deck(self.db, d["deck_id"])
        view = self._view()
        self.assertIsNone(view.deck_id)
        self.assertIn("Kein Deck ausgewählt", view.status.text())
        self.assertEqual(view.add_card(self.main_ids(1)[0]), (0, ""))
        self.assertEqual(self.ui.titles(), ["Kein Deck"])

    def test_add_card_dialog(self):
        cid = self.translated_card()
        deck = ydb.create_deck(self.db, "AAA Dialog")
        view = self._view(deck)

        def pick(dlg):
            dlg.search_box.setText(self.display_name(cid))
            self.select(dlg.list, cid)
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["CardSearchDialog"] = pick
        view.add_card_dialog("side")
        self.assertEqual(ydb.deck_counts(self.db, deck)["side"], 1)

    def _seed_lines(self, deck):
        rows = ydb.deck_cards(self.db, deck, "main")
        starters = [r["card_id"] for r in rows[:2]]
        boss = ydb.deck_cards(self.db, deck, "extra")[0]["card_id"]
        missing = self.unowned_ids(1)[0]
        main = self.seed_combo("Hauptlinie", {starters[0]: "starter", starters[1]: "extender",
                                              boss: "payoff", missing: None},
                               steps=["NS A", "SS B"])
        ydb.set_combo_boss(self.db, main, boss)
        var = self.seed_combo("Gegen Ash", {starters[0]: None})
        ydb.set_combo_parent(self.db, var, main)
        return main, starters, boss, missing

    def test_helper_tabs_with_seeded_combo(self):
        deck = self.own_deck()
        main, starters, boss, missing = self._seed_lines(deck)
        view = self._view(deck)
        self.assertIn("Starthand 5: ≥1 Starter", view.consistency.text())
        roles = self.texts(view.role_summary)
        self.assertTrue(any(t.startswith("— Starter (") for t in roles))
        lines = self.texts(view.boss_lines)
        self.assertEqual(lines[0], f"— {self.display_name(boss)} —")
        self.assertIn("Hauptlinie", lines[1])
        self.assertTrue(lines[1].endswith("↳1"))
        self.assertIn("Branches: Gegen Ash", view.boss_lines.item(1).toolTip())
        self.assertEqual(self.texts(view.combo_list), ["Hauptlinie  —  3/4"])
        self.assertTrue(view.gap_label.text().startswith("Engpass: Handtrap"))
        sug = {view.suggestion_list.item(i).data(UR): view.suggestion_list.item(i)
               for i in range(view.suggestion_list.count())}
        self.assertIn(missing, sug)
        self.assertIn("in 'Hauptlinie' zusammen mit", sug[missing].toolTip())
        self.assertEqual(view.lever_list.count(), len(ydb.deck_main_cards(self.db, deck)))

    def test_helper_groups_and_kpi_header(self):
        deck = self.own_deck()
        self._seed_lines(deck)
        view = self._view(deck)
        # Drei Reiter, Unterseiten per Name.
        self.assertEqual([view.helper_tabs.tabText(i)
                          for i in range(view.helper_tabs.count())],
                         ["Spielen", "Verbessern", "Notizen"])
        self.assertEqual(view.helper_page_names(),
                         ["Kombos", "Fahrplan", "Starthand", "Hebel",
                          "Vorschläge", "Notizen"])
        for name in view.helper_page_names():
            view.show_helper(name)
            self.assertEqual(view.current_helper(), name)
        # Segment-Klick wechselt die Unterseite.
        view.show_helper("Kombos")
        seg = next(b for b in view.findChildren(QPushButton)
                   if b.objectName() == "Segment" and b.text() == "Starthand")
        seg.click()
        self.assertEqual(view.current_helper(), "Starthand")
        # Kennzahlen-Kopf: Kartenzahl, Starter 5/6, Bestand.
        from yugioh_gui.labels import pct
        stats = ydb.deck_consistency(self.db, deck)
        main = ydb.deck_counts(self.db, deck)["main"]
        text = view.kpi.text()
        self.assertIn(f"<b>{main}</b> Karten", text)
        self.assertIn(pct(stats["hands"][5]["starter"]), text)
        self.assertIn(pct(stats["hands"][6]["starter"]), text)
        self.assertIn("Starthänden mit 6 Karten", view.kpi.toolTip())
        missing = sum(a["missing"] for a in ydb.deck_availability(self.db, deck))
        self.assertIn(f"fehlt {missing}" if missing else "Bestand ✓", text)
        # Banliste: geladen + verbotene Karte im Deck -> Warnung.
        card = ydb.deck_main_cards(self.db, deck)[0]["card_id"]
        self.set_banlist({card: "Forbidden"})
        view.refresh()
        self.assertIn("⚠ Banliste 1", view.kpi.text())
        # Ohne Deck.
        view.deck_id = None
        view.refresh()
        self.assertEqual(view.kpi.text(), "Kein Deck gewählt.")

    def test_combo_tab_pieces_steps_and_line_jump(self):
        deck = self.own_deck()
        main, *_ = self._seed_lines(deck)
        view = self._view(deck)
        view.show_helper("Fahrplan")
        self.assertEqual(view.current_helper(), "Fahrplan")
        view._open_line(view.boss_lines.item(1))
        self.assertEqual(view.current_helper(), "Kombos")
        self.assertEqual(view.helper_tabs.currentIndex(), 0)
        self.assertEqual(view.combo_list.currentItem().data(UR), main)
        self.assertEqual(self.texts(view.combo_steps), ["1.  NS A", "2.  SS B"])
        self.assertEqual(sum(t.startswith("✗") for t in self.texts(view.combo_pieces)), 1)
        view._open_line(view.boss_lines.item(0))       # Kopfzeile: nichts
        self.assertEqual(view.combo_list.currentItem().data(UR), main)

    def test_add_missing_pieces(self):
        deck = self.own_deck()
        main, starters, boss, missing = self._seed_lines(deck)
        view = self._view(deck)
        view._select_combo(main)
        view._add_missing()
        self.assertEqual(ydb.combo_coverage(self.db, main, deck)["covered"], 4)
        self.assertEqual(self.ui.messages, [])
        self.assertEqual(view.combo_list.currentItem().data(UR), main)

    def test_add_missing_reports_copy_limit(self):
        cid = self.main_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Limit")
        ydb.add_card_to_deck(self.db, deck, cid, zone="side", count=3)
        combo = ydb.create_combo(self.db, "K")
        ydb.add_combo_card(self.db, combo, cid, 2)
        view = self._view(deck)
        view._select_combo(combo)
        view._add_missing()
        self.assertEqual(self.ui.titles(), ["Nicht alle Bausteine hinzugefügt"])
        self.assertIn("Maximal 3 Kopien", self.ui.last_text())

    def test_simulator(self):
        deck = self.own_deck()
        main, starters, *_ = self._seed_lines(deck)
        view = self._view(deck)
        self.assertEqual(view.sim_cards.count(), len(ydb.deck_main_cards(self.db, deck)))
        self.assertEqual(view.sim_prob.text(), "Karten ankreuzen für die Wahrscheinlichkeit.")
        view._fill_from_combo()
        self.assertEqual(view.sim_prob.text(), "Erst im Reiter 'Kombos' eine Kombo wählen.")
        view._select_combo(main)
        view._fill_from_combo()
        checked = view._checked_sim_copies()
        self.assertEqual(len(checked), 2)
        p5 = ydb.prob_open_all(ydb.deck_counts(self.db, deck)["main"], checked, 5)
        self.assertIn(f"5er {100 * p5:.1f}".replace(".", ","), view.sim_prob.text())
        view.sim_mode_cb.setCurrentIndex(1)            # mindestens eine
        self.assertIn("mindestens eine", view.sim_prob.text())
        random.seed(3)
        view.sim_hand_cb.setCurrentIndex(1)
        view._draw_hand()
        self.assertEqual(view.sim_hand.count(), 6)
        self.assertRegex(view.sim_verdict.text(), r"^(✓ Hand enthält einen Starter\.|✗ Brick)")

    def test_simulator_keeps_checks_across_refresh(self):
        view = self._view(self.own_deck())
        view.sim_cards.item(0).setCheckState(Qt.CheckState.Checked)
        view.refresh()
        self.assertEqual(view.sim_cards.item(0).checkState(), Qt.CheckState.Checked)

    def test_leverage_detail(self):
        deck = self.own_deck()
        self._seed_lines(deck)
        view = self._view(deck)
        self.assertTrue(view.lever_base.text().startswith("Basis (Hand 5): ≥1 Starter"))
        view.lever_list.setCurrentRow(0)
        detail = view.lever_detail.text()
        self.assertIn("· Hand 5:", detail)
        self.assertIn("· Hand 6:", detail)

    def test_suggestion_opens_card_callback(self):
        deck = self.own_deck()
        *_, missing = self._seed_lines(deck)
        view = self._view(deck)
        opened = []
        view.open_card_callback = opened.append
        item = next(view.suggestion_list.item(i) for i in range(view.suggestion_list.count())
                    if view.suggestion_list.item(i).data(UR) == missing)
        view._open_suggestion(item)
        self.assertEqual(opened, [missing])

    def test_new_combo_from_deck(self):
        deck = self.own_deck()
        view = self._view(deck)
        opened = []
        view.open_combo_callback = opened.append

        def fill(dlg):
            dlg.name_edit.setText("Aus dem Deck")
            dlg.list.item(1).setCheckState(Qt.CheckState.Checked)
            dlg.list.item(2).setCheckState(Qt.CheckState.Checked)
            dlg._accept()
            return dlg.result()
        self.ui.dialogs["ComboFromDeckDialog"] = fill
        view._new_combo_from_deck()
        combo = ydb.get_combo(self.db, opened[0])
        self.assertEqual((combo["name"], combo["deck_id"]), ("Aus dem Deck", deck))
        self.assertEqual(len(ydb.combo_cards(self.db, opened[0])), 2)
        self.assertIn("Aus dem Deck  —  2/2", self.texts(view.combo_list))

    def test_export_all_formats(self):
        view = self._view(self.own_deck())
        main = ydb.deck_counts(self.db, view.deck_id)["main"]
        base = os.path.join(self._dir, "export")
        for selected, ext, check in (
            ("YGOPro-Deck (*.ydk)", ".ydk", lambda t: t.startswith("#created by")),
            ("Textdatei (*.txt)", ".txt",
             lambda t: f"== Main Deck ({main}) ==" in t and "    Effekt: " in t),
            ("Markdown (*.md)", ".md", lambda t: t.startswith("# Deck: RDA-Mitsu")),
            ("CSV für Excel (*.csv)", ".csv",
             lambda t: t.startswith("Zone;Anzahl;Name;") and "Effekttext" in t),
        ):
            self.ui.save_paths.append((base, selected))
            view._export_deck()
            with open(base + ext, encoding="utf-8-sig" if ext == ".csv" else "utf-8") as fh:
                self.assertTrue(check(fh.read()), ext)
            self.assertEqual(view.status.text(), f"Deck exportiert nach {base + ext}")
        self.ui.save_paths.append((base, "PDF-Datei (*.pdf)"))
        view._export_deck()
        with open(base + ".pdf", "rb") as fh:
            self.assertTrue(fh.read(4) == b"%PDF")
        self.ui.save_paths.append((base + "-linien", "Textdatei (*.txt)"))
        view._export_combos()
        with open(base + "-linien.txt", encoding="utf-8") as fh:
            self.assertTrue(fh.read().startswith("Kombo-Linien — RDA-Mitsu"))
        view._export_deck()                          # Abbruch im Dialog
        self.assertEqual(self.ui.messages, [])

    def test_import_deck(self):
        view = self._view()
        source = self.own_deck("Sky Striker")
        path = os.path.join(self._dir, "Import.ydk")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(ydb.export_deck_ydk(self.db, source) + "kaputt\n")
        self.ui.open_paths.append((path, ""))
        self.ui.texts.append(("AAA Import", True))
        with self.assert_no_resource_warnings():         # Datei wird geschlossen
            view._import_deck()
        self.assertEqual(view.deck_cb.currentText(), "AAA Import")
        self.assertEqual(ydb.deck_counts(self.db, view.deck_id), ydb.deck_counts(self.db, source))
        self.assertEqual(self.ui.titles(), ["Deck importiert"])      # 'kaputt' gemeldet
        self.assertIn("Nicht lesbare Zeilen (übersprungen): kaputt", self.ui.last_text())

    def test_import_deck_from_markdown_export(self):
        view = self._view()
        source = self.own_deck("Sky Striker")
        path = os.path.join(self._dir, "Export.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(ydb.export_deck_markdown(self.db, source))
        self.ui.open_paths.append((path, ""))
        self.ui.texts.append(("AAA Liste", True))
        view._import_deck()
        self.assertEqual(view.deck_cb.currentText(), "AAA Liste")
        self.assertEqual(ydb.deck_counts(self.db, view.deck_id),
                         ydb.deck_counts(self.db, source))
        self.assertEqual(self.ui.titles(), [])            # nichts zu berichten

    def test_import_deck_from_pdf(self):
        view = self._view()
        ids = [r[0] for r in self.query(
            "SELECT id, name FROM cards WHERE frame_type = 'effect' "
            "AND name NOT LIKE '%(%' ORDER BY id LIMIT 50") if r[1].isascii()][:2]
        names = [self.scalar("SELECT name FROM cards WHERE id = ?", (i,)) for i in ids]
        path = os.path.join(self._dir, "Liste.pdf")
        write_simple_pdf(path, ["Deck: PDF-Deck", "== Main Deck (5) ==",
                                f"3x {names[0]}", "Typ: Effect Monster",
                                "Effekt: 2 Stufe-4-Monster", "== Side Deck (2) ==",
                                f"2x {names[1]}", "1x Gibt es nicht"])
        self.ui.open_paths.append((path, ""))
        self.ui.texts.append(("AAA PDF", True))
        view._import_deck()
        self.assertEqual(self.ui.text_defaults, ["PDF-Deck"])  # aus "Deck:"
        self.assertEqual(ydb.deck_counts(self.db, view.deck_id),
                         {"main": 3, "extra": 0, "side": 2})
        self.assertIn("Gibt es nicht", self.ui.last_text())

    def test_import_pdf_without_text(self):
        view = self._view()
        n_decks = view.deck_cb.count()
        path = os.path.join(self._dir, "Scan.pdf")
        write_simple_pdf(path, [])
        self.ui.open_paths.append((path, ""))
        view._import_deck()
        self.assertEqual(self.ui.titles("warning"), ["Import fehlgeschlagen"])
        self.assertIn("keinen lesbaren Text", self.ui.last_text())
        self.assertEqual(view.deck_cb.count(), n_decks)

    def test_import_unknown_cards_only(self):
        view = self._view()
        n_decks = view.deck_cb.count()
        path = os.path.join(self._dir, "Leer.ydk")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("#main\n999999999\n")
        self.ui.open_paths.append((path, ""))
        self.ui.texts.append(("Leer", True))
        view._import_deck()
        self.assertEqual(self.ui.titles("warning"), ["Import fehlgeschlagen"])
        self.assertEqual(view.deck_cb.count(), n_decks)

    def test_corpus_buttons(self):
        view = self._view()
        counts = []
        self.ui.dialogs["DeckCorpusDiffDialog"] = lambda d: (
            counts.append(d.ref_cb.count()) or QDialog.DialogCode.Accepted)
        self.ui.dialogs["ReferenceDeckDialog"] = lambda d: QDialog.DialogCode.Accepted
        n_own, n_refs = len(ydb.list_decks(self.db)) - 1, self.n_refs()
        view._open_corpus_diff()
        view._open_corpus()
        for r in ydb.list_reference_decks(self.db):
            ydb.delete_deck(self.db, r["deck_id"])
        view._open_corpus_diff()                 # eigene Decks reichen
        self.assertEqual(counts, [n_own + n_refs, n_own])
        for d in ydb.list_decks(self.db):
            if d["deck_id"] != view.deck_id:
                ydb.delete_deck(self.db, d["deck_id"])
        view._open_corpus_diff()
        self.assertEqual(self.ui.titles(), ["Vergleich"])

    def test_card_detail_dialog_is_reused(self):
        view = self._view(self.own_deck())
        cid = ydb.deck_cards(self.db, view.deck_id, "extra")[0]["card_id"]
        view.panels["extra"]._on_double_click(view.panels["extra"].list.item(0))
        dlg = view._detail_dialog
        self.assertTrue(dlg.isVisible())
        self.assertEqual(dlg.current_id, cid)
        view.open_card_detail(self.main_ids(1)[0])
        self.assertIs(view._detail_dialog, dlg)
        dlg.close()


# ---------------------------------------------------------------------------
# CollectionView
# ---------------------------------------------------------------------------

class CollectionViewTests(_ViewTestCase):
    def _data_rows(self, view):
        return [r for r in range(view.table.rowCount()) if view._card_id_at(r) is not None]

    def _row_of(self, view, card_id):
        return next(r for r in range(view.table.rowCount())
                    if view._card_id_at(r) == card_id)

    def test_context_menu_actions(self):
        card = self.main_ids(1)[0]
        ydb.add_to_collection(self.db, card, 2)
        view = self.track(CollectionView(self.repo))
        view.resize(1200, 700)
        view.show()
        QApplication.processEvents()
        row = self._row_of(view, card)
        pos = view.table.visualItemRect(view.table.item(row, 0)).center()
        menu = self.track(view.context_menu_at(pos))
        self.assertEqual(view.table.currentRow(), row)
        texts = [a.text() for a in menu.actions() if a.text()]
        self.assertEqual(texts, ["Details…", "Drucke bearbeiten…",
                                 "Auf die Wunschliste ☆", "Karte entfernen"])
        self.assertIs(menu.actions()[-1], view.remove_action)
        menu.actions()[2].trigger()
        self.assertEqual(ydb.wishlist_quantity(self.db, card), 1)
        row = self._row_of(view, card)
        pos = view.table.visualItemRect(view.table.item(row, 0)).center()
        menu = self.track(view.context_menu_at(pos))
        wish = next(a for a in menu.actions() if "Wunschliste" in a.text())
        self.assertEqual(wish.text(), "Von der Wunschliste nehmen")
        wish.trigger()
        self.assertEqual(ydb.wishlist_quantity(self.db, card), 0)
        # Entfernen ueber das Menue = dieselbe Aktion wie der Knopf (mit Rueckfrage).
        row = self._row_of(view, card)
        pos = view.table.visualItemRect(view.table.item(row, 0)).center()
        self.track(view.context_menu_at(pos)).actions()[-1].trigger()
        self.assertIn("Karte entfernen", self.ui.titles("question"))
        self.assertEqual(self.scalar(
            "SELECT COUNT(*) FROM collection WHERE card_id = ?", (card,)), 0)
        # Kopfzeile: kein Menue.
        header = next(r for r in range(view.table.rowCount())
                      if view._card_id_at(r) is None)
        hpos = view.table.visualItemRect(view.table.item(header, 0)).center()
        self.assertIsNone(view.context_menu_at(hpos))

    def test_compact_table_layout(self):
        view = self.track(CollectionView(self.repo))
        view.resize(1200, 700)
        view.show()
        QApplication.processEvents()
        view._apply_filters()
        header = view.table.horizontalHeader()
        self.assertTrue(header.defaultAlignment() & Qt.AlignmentFlag.AlignLeft)
        self.assertEqual(view.table.columnWidth(view.COL_QTY), 70)
        # "Drucke" so breit wie der laengste Eintrag (gedeckelt), der Name
        # bekommt den Rest.
        fm = view.table.fontMetrics()
        widest = max([fm.horizontalAdvance("Drucke")]
                     + [fm.horizontalAdvance(view.table.item(r, view.COL_PRINTS).text())
                        for r in self._data_rows(view)])
        expected = min(widest + 28, max(160, view.table.viewport().width() // 2))
        self.assertEqual(view.table.columnWidth(view.COL_PRINTS), expected)
        self.assertGreater(view.table.columnWidth(0), view.table.columnWidth(view.COL_PRINTS))
        self.assertLess(view.table.verticalHeader().defaultSectionSize(), 30)

    def test_one_row_per_card_with_prints(self):
        """Eine Karte = eine Zeile; die Drucke schluesseln nur die Menge auf."""
        cid = self.unowned_ids(1)[0]
        ydb.add_to_collection(self.db, cid, 2, set_code="RA01-DE008", language="DE")
        ydb.add_to_collection(self.db, cid, 1, set_code="MP22-EN257", language="EN")
        ydb.add_to_collection(self.db, cid, 3)
        view = self.track(CollectionView(self.repo))
        rows = [r for r in self._data_rows(view) if view._card_id_at(r) == cid]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(view.table.item(row, 1).data(Qt.ItemDataRole.EditRole), 6)
        self.assertEqual(view.table.item(row, 2).text(),
                         "2× RA01-DE008 (DE) · 1× MP22-EN257 (EN) · 3× ohne Set")
        # Mehrere Drucke: Menge nicht direkt editierbar, Doppelklick -> Dialog.
        self.assertIsNone(view._single_entry(row))
        self.assertFalse(view.table.item(row, 1).flags() & Qt.ItemFlag.ItemIsEditable)
        opened = []
        self.ui.dialogs["CollectionPrintsDialog"] = lambda d: (
            opened.append(d.card_id), QDialog.DialogCode.Accepted)[1]
        view._open_detail(row, 1)
        view._open_detail(row, 2)
        self.assertEqual(opened, [cid, cid])

    def test_prints_dialog_edits_merges_adds_and_removes(self):
        from yugioh_gui.collection import CollectionPrintsDialog
        from tests._support import pump
        cid = self.unowned_ids(1)[0]
        codes = [c["code"] for c in ydb.card_set_choices(self.db, cid)]
        if not codes:
            self.skipTest("Karte ohne Sets")
        en_code, de_code = codes[0], ydb.localize_set_code(codes[0], "DE")
        a = ydb.add_to_collection(self.db, cid, 1)
        b = ydb.add_to_collection(self.db, cid, 2, set_code=en_code, language="EN")
        dlg = self.track(CollectionPrintsDialog(self.repo, cid))
        self.assertEqual(dlg.table.rowCount(), 2)
        self.assertEqual(dlg.total.text(), "3 Exemplar(e) in 2 Druck(en)")

        def row_of(entry):
            return next(r for r in range(dlg.table.rowCount()) if dlg._entry_at(r) == entry)

        # Set-Editor bietet die Sets der Karte in deutscher Schreibweise an.
        delegate = dlg.table.itemDelegateForColumn(dlg.COL_SET)
        editor = delegate.createEditor(dlg.table, None,
                                       dlg.table.model().index(row_of(a), dlg.COL_SET))
        self.assertIn(de_code, [editor.itemText(i).split(" · ")[0]
                                for i in range(editor.count())])
        editor.deleteLater()
        dlg.table.item(row_of(a), dlg.COL_SET).setData(Qt.ItemDataRole.EditRole, de_code)
        pump()
        self.assertEqual(tuple(self.query("SELECT set_code, language FROM collection "
                                          "WHERE entry_id = ?", (a,))[0]), (de_code, "DE"))
        # Sprache EN -> Code wird umgeschrieben -> gleicher Druck wie b -> Merge.
        dlg.table.item(row_of(a), dlg.COL_LANG).setData(Qt.ItemDataRole.EditRole, "EN")
        pump()
        self.assertIsNone(self.scalar("SELECT 1 FROM collection WHERE entry_id = ?", (a,)))
        self.assertEqual(dlg.table.rowCount(), 1)
        self.assertEqual(dlg._entry_at(dlg.table.currentRow()), b)
        dlg.table.item(0, dlg.COL_QTY).setData(Qt.ItemDataRole.EditRole, 5)
        pump()
        self.assertEqual(self.scalar("SELECT quantity FROM collection WHERE entry_id = ?",
                                     (b,)), 5)
        dlg.add_qty.setValue(2)
        dlg._add_print()                                     # (ohne Set), DE
        self.assertEqual(dlg.table.rowCount(), 2)
        dlg.table.setCurrentCell(row_of(b), 0)
        dlg._remove_print()
        self.assertIsNone(self.scalar("SELECT 1 FROM collection WHERE entry_id = ?", (b,)))
        self.assertEqual(dlg.total.text(), "2 Exemplar(e) in 1 Druck(en)")
        self.assertTrue(dlg.changed)

    def test_initial_table_and_summary(self):
        view = self.track(CollectionView(self.repo))
        unique_cards = self.scalar("SELECT COUNT(DISTINCT card_id) FROM collection")
        self.assertEqual(len(self._data_rows(view)), unique_cards)
        entries, unique, total, untranslated = ydb.collection_summary_stats(self.db)
        self.assertGreater(untranslated, 0, "Dev-DB braucht unuebersetzte Bestandskarten")
        self.assertEqual(view.summary.text(),
                         f"{unique} verschiedene Karten  ·  {total} Karten gesamt  ·  "
                         f"{entries} Drucke  ·  {untranslated} ohne deutsche Übersetzung")
        self.assertTrue(view.table.item(0, 0).text().startswith("Main-Deck-Monster  ("))
        self.assertEqual(view.filter_attr.itemData(0), None)
        self.assertEqual(view.filter_attr.count() - 1,
                         len(ydb.collection_distinct(self.db, "attribute")))

    def test_groups_split_main_and_extra_monsters(self):
        view = self.track(CollectionView(self.repo))
        heads = [view.table.item(r, 0).text().rsplit("  (", 1)[0]
                 for r in range(view.table.rowCount()) if view._card_id_at(r) is None]
        self.assertEqual(heads[:2], ["Main-Deck-Monster", "Extra-Deck-Monster"])
        # Jede Gruppe alphabetisch; Karten der Extra-Gruppe sind Extra-Monster.
        group, rows_by = None, {}
        for r in range(view.table.rowCount()):
            if view._card_id_at(r) is None:
                group = view.table.item(r, 0).text().rsplit("  (", 1)[0]
            else:
                rows_by.setdefault(group, []).append(view.table.item(r, 0).text())
        from tests._support import name_order
        for names in rows_by.values():
            self.assertEqual(names, sorted(names, key=name_order))
        extra = {c["name_de"] or c["name"] for c in
                 ydb.list_collection_cards(self.db, category="extra_monster")}
        self.assertEqual(set(rows_by["Extra-Deck-Monster"]), extra)
        # Klasse-Filter kennt beide Monster-Gruppen und "alle Monster".
        data = [view.filter_cat.itemData(i) for i in range(view.filter_cat.count())]
        self.assertEqual(data[:4], [None, "monster", "main_monster", "extra_monster"])
        view.filter_cat.setCurrentIndex(data.index("extra_monster"))
        self.assertEqual(len(self._data_rows(view)), len(extra))

    def test_reset_and_text_search_options(self):
        view = self.track(CollectionView(self.repo))
        all_rows = len(self._data_rows(view))
        view.filter_text.setText("friedhof")
        view.filter_in_text.setChecked(True)
        view._apply_filters()
        with_text = len(self._data_rows(view))
        self.assertEqual(with_text, len(ydb.list_collection_cards(
            self.db, text="friedhof", in_text=True)))
        view.filter_cat.setCurrentIndex(view.filter_cat.findData("spell"))
        view.filter_untranslated.setChecked(True)
        view.filter_use.setCurrentIndex(view.filter_use.findData("free"))
        calls = []
        orig = view._apply_filters
        view._apply_filters = lambda: (calls.append(1), orig())[1]
        view.reset_filters()
        self.assertEqual(calls, [1])                 # genau ein Neuaufbau
        self.assertEqual(view.filter_text.text(), "")
        self.assertFalse(view.filter_in_text.isChecked())
        self.assertFalse(view.filter_untranslated.isChecked())
        self.assertIsNone(view.filter_cat.currentData())
        self.assertIsNone(view.filter_use.currentData())
        self.assertEqual(len(self._data_rows(view)), all_rows)

    def test_usage_filter(self):
        view = self.track(CollectionView(self.repo))
        self.assertEqual([view.filter_use.itemData(i) for i in range(view.filter_use.count())],
                         [None, "free", "in_decks", "wish"])
        for key in ("free", "in_decks"):
            view.filter_use.setCurrentIndex(view.filter_use.findData(key))
            self.assertEqual(len(self._data_rows(view)),
                             len(ydb.list_collection_cards(self.db, usage=key)))
            self.assertTrue(view._filters_active())
        owned = ydb.list_collection_cards(self.db)[0]["card_id"]
        ydb.add_to_wishlist(self.db, owned, 4)
        view.filter_use.setCurrentIndex(view.filter_use.findData("wish"))
        rows = self._data_rows(view)
        self.assertEqual(len(rows), 1)
        self.assertTrue(view.table.item(rows[0], 0).text().endswith("★"))
        # Export folgt dem Filter.
        path = os.path.join(self._dir, "wunsch_sammlung")
        self.ui.save_paths.append((path, "Textdatei (*.txt)"))
        view._export()
        with open(path + ".txt", encoding="utf-8") as fh:
            self.assertIn("auf der Wunschliste", fh.readline())


    def test_set_overview_dialog_filters_collection(self):
        from yugioh_gui.collection import SetOverviewDialog
        dlg = self.track(SetOverviewDialog(self.repo))
        sets = ydb.collection_set_overview(self.db)
        self.assertEqual(dlg.table.rowCount(), len(sets))
        # Sortieren per Kopf: Anteil numerisch (nicht als Text).
        dlg.table.sortItems(3, Qt.SortOrder.AscendingOrder)
        values = [dlg.table.item(r, 3).data(Qt.ItemDataRole.UserRole)
                  for r in range(dlg.table.rowCount())]
        self.assertEqual(values, sorted(values))
        prefix = sets[0]["prefix"]
        dlg.filter.setText(prefix)
        visible = [r for r in range(dlg.table.rowCount()) if not dlg.table.isRowHidden(r)]
        self.assertTrue(visible)
        row = next(r for r in visible if dlg.table.item(r, 0).text() == prefix)
        dlg._choose(row)
        self.assertEqual(dlg.chosen, prefix)
        # Uebernahme in die Sammlung: Filter auf das Set-Kuerzel.
        view = self.track(CollectionView(self.repo))
        view.show_set(prefix)
        self.assertEqual(view.filter_text.text(), prefix + "-")
        shown = {view._card_id_at(r) for r in self._data_rows(view)}
        self.assertEqual(shown, {c["card_id"] for c in
                                 ydb.list_collection_cards(self.db, text=prefix + "-")})
        self.assertEqual(len(shown), sets[0]["owned"])

    def test_prints_dialog_edition_condition_notes(self):
        from yugioh_gui.collection import CollectionPrintsDialog
        from tests._support import pump
        cid = self.unowned_ids(1)[0]
        a = ydb.add_to_collection(self.db, cid, 1)
        b = ydb.add_to_collection(self.db, cid, 2, edition="1st", condition="NM")
        dlg = self.track(CollectionPrintsDialog(self.repo, cid))

        def row_of(entry):
            return next(r for r in range(dlg.table.rowCount()) if dlg._entry_at(r) == entry)

        # Auswahl mit Kuerzel + Langname, gespeichert wird das Kuerzel.
        delegate = dlg.table.itemDelegateForColumn(dlg.COL_CONDITION)
        index = dlg.table.model().index(row_of(a), dlg.COL_CONDITION)
        editor = delegate.createEditor(dlg.table, None, index)
        self.assertIn("NM — Near Mint", [editor.itemText(i) for i in range(editor.count())])
        editor.setCurrentIndex(editor.findData("EX"))
        delegate.setModelData(editor, dlg.table.model(), index)
        editor.deleteLater()
        pump()
        self.assertEqual(self.scalar("SELECT condition FROM collection WHERE entry_id = ?",
                                     (a,)), "EX")
        # Eigener Text bleibt moeglich.
        editor = delegate.createEditor(dlg.table, None, index)
        editor.setEditText("leicht verbogen")
        delegate.setModelData(editor, dlg.table.model(), index)
        editor.deleteLater()
        pump()
        self.assertEqual(self.scalar("SELECT condition FROM collection WHERE entry_id = ?",
                                     (a,)), "leicht verbogen")
        # Notiz: kein Zusammenfuehren, kein Neuaufbau noetig.
        dlg.table.item(row_of(a), dlg.COL_NOTES).setText("Tauschordner")
        self.assertEqual(self.scalar("SELECT notes FROM collection WHERE entry_id = ?",
                                     (a,)), "Tauschordner")
        # Edition + Zustand wie b -> zusammengefuehrt.
        dlg.table.item(row_of(a), dlg.COL_EDITION).setData(Qt.ItemDataRole.EditRole, "1st")
        pump()
        dlg.table.item(row_of(a), dlg.COL_CONDITION).setData(Qt.ItemDataRole.EditRole, "NM")
        pump()
        self.assertEqual(dlg.table.rowCount(), 1)
        self.assertEqual(tuple(self.query("SELECT entry_id, quantity, notes FROM collection "
                                          "WHERE card_id = ?", (cid,))[0]),
                         (b, 3, "Tauschordner"))
        self.assertTrue(dlg.changed)

    def test_set_missing_dialog(self):
        from yugioh_gui.collection import SetMissingDialog, SetOverviewDialog
        sets = [s for s in ydb.collection_set_overview(self.db) if s["owned"] < s["total"]]
        if not sets:
            self.skipTest("kein unvollstaendiges Set")
        prefix = sets[0]["prefix"]
        overview = self.track(SetOverviewDialog(self.repo))
        row = next(r for r in range(overview.table.rowCount())
                   if overview.table.item(r, 0).text() == prefix)
        seen = []
        self.ui.dialogs["SetMissingDialog"] = lambda d: seen.append(d.table.rowCount()) or 0
        overview.open_missing(row)
        missing = ydb.set_missing_cards(self.db, prefix)
        self.assertEqual(seen, [len(missing)])
        dlg = self.track(SetMissingDialog(self.repo, prefix))
        self.assertEqual(dlg.table.item(0, 1).text(), missing[0]["name"])
        self.assertIn(str(len(missing)), dlg.info.text())
        # Doppelklick oeffnet die Karte (Navigation).
        opened = []
        from yugioh_gui import navigation
        navigation.set_card_opener(opened.append)
        self.addCleanup(navigation.set_card_opener, None)
        dlg._open_card(0)
        self.assertEqual(opened, [missing[0]["card_id"]])
        # Export als CSV.
        path = os.path.join(self._dir, "fehlend")
        self.ui.save_paths.append((path, "CSV für Excel (*.csv)"))
        dlg.export_btn.click()
        with open(path + ".csv", encoding="utf-8-sig") as fh:
            self.assertEqual(len(fh.read().strip().splitlines()), len(missing) + 1)
        # Umschalten auf fehlende Seltenheiten.
        rar = ydb.set_missing_rarities(self.db, prefix)
        dlg.mode_cb.setCurrentIndex(1)
        self.assertEqual(dlg.windowTitle(), f"Fehlende Seltenheiten — {prefix}")
        self.assertEqual(dlg.table.columnCount(), 4)
        self.assertEqual(dlg.table.rowCount(), len(rar))
        self.assertEqual(dlg.table.item(0, 2).text(), rar[0]["rarity"])
        # Zwei Seltenheiten derselben Karte -> Ziel Bestand + 2, Notiz mit beiden.
        card = next(cid for cid in {i["card_id"] for i in rar}
                    if sum(i["card_id"] == cid for i in rar) >= 2)
        rows = [r for r, i in enumerate(rar) if i["card_id"] == card][:2]
        dlg.table.clearSelection()
        for r in rows:
            dlg.table.selectionModel().select(
                dlg.table.model().index(r, 0),
                dlg.table.selectionModel().SelectionFlag.Select
                | dlg.table.selectionModel().SelectionFlag.Rows)
        self.assertEqual(dlg.add_to_wishlist(), 1)
        wish = {w["card_id"]: w for w in ydb.list_wishlist(self.db)}[card]
        self.assertEqual(wish["quantity"], rar[rows[0]]["owned"] + 2)
        self.assertIn(f"{prefix}: {rar[rows[0]]['rarity']}, {rar[rows[1]]['rarity']}",
                      wish["notes"])
        path = os.path.join(self._dir, "fehlend_rar")
        self.ui.save_paths.append((path, "CSV für Excel (*.csv)"))
        dlg.export_btn.click()
        with open(path + ".csv", encoding="utf-8-sig") as fh:
            self.assertEqual(len(fh.read().strip().splitlines()), len(rar) + 1)
        seen.clear()
        overview.open_missing(row, by_rarity=True)
        self.assertEqual(seen, [len(rar)])
        col = overview.COLUMNS.index("Seltenheiten")
        self.assertEqual(overview.table.item(row, col).text(),
                         f"{sets[0]['rarity_owned']}/{sets[0]['rarity_total']}")

    def test_import_csv_add_and_replace(self):
        from yugioh_gui.collection import IMPORT_BACKUP_SUFFIX
        view = self.track(CollectionView(self.repo))
        before = ydb.collection_stats(self.db)
        path = os.path.join(self._dir, "export.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write(ydb.export_collection_csv(self.db))
            fh.write("1;Gibt es nicht;;;;;;;;;;;;;\r\n")
        # Abbrechen: nichts passiert.
        view.import_csv(path)
        self.assertEqual(self.ui.unexpected, ["CollectionImportDialog"])
        self.ui.unexpected.clear()
        self.assertEqual(ydb.collection_stats(self.db), before)

        reports = []

        def add(dlg):
            reports.append((len(dlg.problems), dlg.ok_btn.isEnabled()))
            dlg._accept()
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["CollectionImportDialog"] = add
        view.import_csv(path)
        self.assertEqual(reports, [(1, True)])
        self.assertEqual(ydb.collection_stats(self.db)[2], 2 * before[2])
        self.assertIn("1 Zeile(n) übersprungen", view.last_import_message)

        def replace(dlg):
            dlg.replace_radio.setChecked(True)
            dlg._accept()
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["CollectionImportDialog"] = replace
        view.import_csv(path)
        self.assertEqual(ydb.collection_stats(self.db), before)
        self.assertTrue(os.path.isfile(self.db + IMPORT_BACKUP_SUFFIX))
        # Die Sicherung haelt den Stand VOR dem Ersetzen (doppelte Mengen).
        self.assertEqual(ydb.collection_stats(self.db + IMPORT_BACKUP_SUFFIX)[2],
                         2 * before[2])
        shown = {view._card_id_at(r) for r in self._data_rows(view)}
        self.assertEqual(len(shown), before[1])

        # Datei ohne Kartenspalte: Warnung, kein Dialog.
        bad = os.path.join(self._dir, "kaputt.csv")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("a;b\n1;2\n")
        view.import_csv(bad)
        self.assertIn("Import nicht möglich", self.ui.titles())
        self.assertEqual(ydb.collection_stats(self.db), before)

    def test_lists_menu(self):
        view = self.track(CollectionView(self.repo))
        labels = [a.text() for a in view.lists_btn.menu().actions()]
        self.assertEqual(labels, ["Sets…", "Wunschliste…", "Überschuss / Tausch…"])
        seen = []
        for name in ("SetOverviewDialog", "WishlistDialog", "SurplusDialog"):
            self.ui.dialogs[name] = lambda d, n=name: seen.append(n) or 0
        for action in view.lists_btn.menu().actions():
            action.trigger()
        self.assertEqual(seen, ["SetOverviewDialog", "WishlistDialog", "SurplusDialog"])

    def test_wishlist_dialog(self):
        from yugioh_gui.collection import WishlistDialog
        from tests._support import pump
        a, b = self.unowned_ids(2)
        dlg = self.track(WishlistDialog(self.repo))
        self.assertEqual(dlg.table.rowCount(), 0)
        self.assertFalse(dlg.export_btn.isEnabled())

        def pick(card_id):
            def handler(d):
                d.search_box.setText(str(card_id))
                for i in range(d.list.count()):
                    if d.list.item(i).data(Qt.ItemDataRole.UserRole) == card_id:
                        d.list.setCurrentRow(i)
                return QDialog.DialogCode.Accepted
            return handler
        for cid in (a, b):
            self.ui.dialogs["CardSearchDialog"] = pick(cid)
            dlg._add_card()
        self.assertEqual({w["card_id"] for w in ydb.list_wishlist(self.db)}, {a, b})
        self.assertEqual(dlg.table.rowCount(), 2)
        row = next(r for r in range(2) if dlg._card_at(r) == a)
        dlg.table.item(row, dlg.COL_QTY).setData(Qt.ItemDataRole.EditRole, 3)
        pump()
        self.assertEqual(ydb.wishlist_quantity(self.db, a), 3)
        row = next(r for r in range(2) if dlg._card_at(r) == a)
        self.assertEqual(dlg.table.item(row, 3).text(), "3")
        dlg.table.item(row, dlg.COL_NOTES).setText("für Deck X")
        notes = {w["card_id"]: w["notes"] for w in ydb.list_wishlist(self.db)}
        self.assertEqual(notes[a], "für Deck X")
        # b besitzen -> erfuellt -> aufraeumen.
        ydb.add_to_collection(self.db, b, 1)
        dlg.reload()
        self.assertTrue(dlg.clean_btn.isEnabled())
        dlg._remove_fulfilled()
        self.assertEqual([w["card_id"] for w in ydb.list_wishlist(self.db)], [a])
        dlg.table.setCurrentCell(0, 0)
        dlg._remove()
        self.assertEqual(ydb.list_wishlist(self.db), [])

    def test_wishlist_dialog_deck_filter(self):
        from yugioh_gui.collection import WishlistDialog
        a, b = self.unowned_ids(2)
        deck = ydb.create_deck(self.db, "AAA Wunschdeck")
        ydb.add_card_to_deck(self.db, deck, a, count=2)
        ydb.add_to_wishlist(self.db, a, 2)
        ydb.add_to_wishlist(self.db, b, 1)
        dlg = self.track(WishlistDialog(self.repo))
        ids = lambda: [dlg._card_at(r) for r in range(dlg.table.rowCount())]
        self.assertEqual(sorted(ids()), sorted([a, b]))
        row = ids().index(a)
        self.assertEqual(dlg.table.item(row, dlg.COL_DECKS).text(), "AAA Wunschdeck 2x")
        dlg.deck_cb.setCurrentIndex(dlg.deck_cb.findData(deck))
        self.assertEqual(ids(), [a])
        self.assertIn("für AAA Wunschdeck", dlg.summary.text())
        path = os.path.join(self._dir, "wunsch_deck")
        self.ui.save_paths.append((path, "CSV für Excel (*.csv)"))
        dlg.export_btn.click()
        with open(path + ".csv", encoding="utf-8-sig") as fh:
            self.assertEqual(len(fh.read().strip().splitlines()), 2)
        dlg.deck_cb.setCurrentIndex(dlg.deck_cb.findData(dlg.NO_DECK))
        self.assertEqual(ids(), [b])
        # Notiz-Spalte bleibt editierbar (Spalte verschoben).
        dlg.table.item(0, dlg.COL_NOTES).setText("später")
        self.assertEqual(ydb.list_wishlist(self.db, without_deck=True)[0]["notes"], "später")

    def test_surplus_give_away(self):
        from yugioh_gui.collection import SurplusDialog, GiveAwayDialog
        card = self.unowned_ids(1)[0]
        ydb.add_to_collection(self.db, card, 3)
        ydb.add_to_collection(self.db, card, 2, set_code="LOB-EN001")
        dlg = self.track(SurplusDialog(self.repo))
        self.assertFalse(dlg.give_btn.isEnabled())
        row = next(r for r in range(dlg.table.rowCount())
                   if dlg.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == card)
        dlg.table.selectRow(row)
        self.assertTrue(dlg.give_btn.isEnabled())
        seen = {}

        def give(d):
            seen["ok"] = d.ok_btn.isEnabled()                # mehrere Drucke: 0 vorbelegt
            d.spins[0][1].setValue(d.spins[0][1].maximum())
            d.spins[1][1].setValue(1)
            seen["note"] = d.note.text()
            d._accept()
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["GiveAwayDialog"] = give
        total = sum(e["quantity"] for e in dlg._current()["entries"][:1]) + 1
        self.assertEqual(dlg.give_away(), total)
        self.assertFalse(seen["ok"])
        self.assertIn(f"Abgeben: {total}", seen["note"])
        owned = self.scalar("SELECT COALESCE(SUM(quantity),0) FROM collection "
                            "WHERE card_id = ?", (card,))
        self.assertEqual(owned, 5 - total)
        self.assertEqual(dlg.given, total)
        # Einzeldruck: Ueberschuss vorbelegt; mehr als uebrig -> Hinweis.
        item = {"name": "X", "owned": 4, "surplus": 2,
                "entries": [{"entry_id": 1, "quantity": 4, "set_code": None,
                             "language": None, "rarity": None, "edition": None,
                             "condition": None}]}
        g = self.track(GiveAwayDialog(item))
        self.assertEqual(g.total(), 2)
        g.spins[0][1].setValue(3)
        self.assertIn("1 mehr als übrig", g.note.text())

    def test_shopping_list_opens_with_current_deck(self):
        from yugioh_gui.deck import DeckView
        view = self.track(DeckView(self.repo))
        deck = self.own_deck("RDA-Mitsu")
        view.select_deck(deck)
        self.assertEqual(view.deck_id, deck)
        seen = []
        self.ui.dialogs["ShoppingListDialog"] = lambda d: seen.append(d.deck_cb.currentData()) or 0
        view._open_shopping_list()
        self.assertEqual(seen, [deck])

    def test_shopping_list_deck_filter(self):
        from yugioh_gui.deck_dialogs import ShoppingListDialog
        a = self.unowned_ids(1)[0]
        deck = ydb.create_deck(self.db, "AAA Einkauf")
        ydb.add_card_to_deck(self.db, deck, a, count=2)
        dlg = self.track(ShoppingListDialog(self.repo, deck_id=deck))
        self.assertEqual(dlg.deck_cb.currentData(), deck)
        ids = [dlg.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
               for r in range(dlg.table.rowCount())]
        self.assertEqual(ids, [i["card_id"] for i in ydb.deck_shopping_list(self.db, deck)])
        self.assertIn(a, ids)
        self.assertIn("für AAA Einkauf", dlg.summary.text())
        self.assertIn("dieses Deck", dlg.hint.text())
        dlg.table.selectRow(ids.index(a))
        dlg.mark_bought()
        self.assertNotIn(a, [dlg.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                             for r in range(dlg.table.rowCount())])
        path = os.path.join(self._dir, "einkauf_deck")
        self.ui.save_paths.append((path, "Textdatei (*.txt)"))
        dlg._export()
        with open(path + ".txt", encoding="utf-8") as fh:
            self.assertTrue(fh.readline().startswith("Einkaufsliste — für AAA Einkauf"))
        dlg.deck_cb.setCurrentIndex(0)                       # alle Decks
        self.assertEqual(dlg.table.rowCount(), len(ydb.shopping_list(self.db)))

    def test_surplus_dialog(self):
        from yugioh_gui.collection import SurplusDialog
        dlg = self.track(SurplusDialog(self.repo))
        self.assertEqual(dlg.table.rowCount(), len(ydb.collection_surplus(self.db)))
        dlg.keep.setValue(3)
        self.assertEqual(dlg.table.rowCount(), len(ydb.collection_surplus(self.db, keep=3)))
        self.assertEqual(dlg.table.item(0, 1).text(), str(dlg.items[0]["surplus"]))
        path = os.path.join(self._dir, "tausch")
        self.ui.save_paths.append((path, "Textdatei (*.txt)"))
        dlg.export_btn.click()
        with open(path + ".txt", encoding="utf-8") as fh:
            self.assertIn("behalten: mindestens 3 je Karte", fh.read())

    def test_collection_and_search_show_wish_star(self):
        from yugioh_gui.search import SearchView, WISH_MARK
        owned = ydb.list_collection_cards(self.db)[0]
        ydb.add_to_wishlist(self.db, owned["card_id"], owned["quantity"] + 1)
        view = self.track(CollectionView(self.repo))
        view.refresh()
        row = next(r for r in range(view.table.rowCount())
                   if view._card_id_at(r) == owned["card_id"])
        self.assertTrue(view.table.item(row, 0).text().endswith("★"))
        self.assertIn("Wunschliste", view.table.item(row, 0).toolTip())
        # Suche: Filter 'auf der Wunschliste', ☆/★ im Detail zieht die Zeile nach.
        sv = self.track(SearchView(self.repo))
        sv.owned_cb.setCurrentIndex(sv.owned_cb.findData("wish"))
        sv.search()
        self.assertEqual(sv.result_ids(), [owned["card_id"]])
        self.assertTrue(sv.results.item(0).text().endswith(WISH_MARK))
        sv.select_card(owned["card_id"])
        sv.detail.wish_btn.click()                       # entfernt
        self.assertFalse(sv.results.item(0).text().endswith("★"))
        sv.detail.wish_btn.click()                       # wieder drauf
        self.assertTrue(sv.results.item(0).text().endswith(WISH_MARK))
        sv.reset_filters()
        self.assertIsNone(sv.owned_cb.currentData())

    def test_detail_panel_wish_toggle_and_set_missing(self):
        from yugioh_gui.carddetail import DetailPanel
        from yugioh_gui.collection import SetMissingDialog
        cid = self.unowned_ids(1)[0]
        panel = self.track(DetailPanel(self.repo))
        panel.show_card(self.repo.get_card(cid))
        self.assertEqual(panel.wish_btn.text(), "☆")
        panel.wish_btn.click()
        self.assertEqual(ydb.wishlist_quantity(self.db, cid), 1)
        self.assertEqual(panel.wish_btn.text(), "★")
        self.assertIn("Wunsch: 1", panel.coll_box.title())
        panel.wish_btn.click()
        self.assertEqual(ydb.wishlist_quantity(self.db, cid), 0)
        # Fehlende Set-Karten: Auswahl (oder alle) auf die Wunschliste.
        sets = [s for s in ydb.collection_set_overview(self.db) if s["owned"] < s["total"]]
        dlg = self.track(SetMissingDialog(self.repo, sets[0]["prefix"]))
        dlg.table.selectRow(0)
        self.assertEqual(dlg.add_to_wishlist(), 1)
        self.assertEqual([w["card_id"] for w in ydb.list_wishlist(self.db)],
                         [dlg.cards[0]["card_id"]])
        dlg.table.clearSelection()
        self.assertEqual(dlg.add_to_wishlist(), len(dlg.cards))
        self.assertEqual(len(ydb.list_wishlist(self.db)), len(dlg.cards))

    def test_prints_dialog_rarity(self):
        from yugioh_gui.collection import CollectionPrintsDialog
        from tests._support import pump
        row = self.query(
            "SELECT cs.card_id, cs.set_code FROM card_sets cs WHERE cs.set_code LIKE '%-EN%' "
            "AND cs.card_id NOT IN (SELECT card_id FROM collection) "
            "GROUP BY cs.card_id, cs.set_code HAVING COUNT(DISTINCT cs.rarity) > 1 LIMIT 1")[0]
        cid, en_code = row["card_id"], row["set_code"]
        de_code = ydb.localize_set_code(en_code, "DE")
        rarities = ydb.card_set_rarities(self.db, cid, en_code)
        a = ydb.add_to_collection(self.db, cid, 1, set_code=de_code, language="DE")
        dlg = self.track(CollectionPrintsDialog(self.repo, cid))
        delegate = dlg.table.itemDelegateForColumn(dlg.COL_RARITY)
        editor = delegate.createEditor(dlg.table, None,
                                       dlg.table.model().index(0, dlg.COL_RARITY))
        self.assertEqual([editor.itemText(i) for i in range(1, editor.count())], rarities)
        editor.deleteLater()
        dlg.table.item(0, dlg.COL_RARITY).setData(Qt.ItemDataRole.EditRole, rarities[0])
        pump()
        self.assertEqual(self.scalar("SELECT rarity FROM collection WHERE entry_id = ?",
                                     (a,)), rarities[0])
        # Picker: Set waehlen -> Seltenheiten des Sets; Hinzufuegen mit Seltenheit.
        picker = dlg.picker
        picker.lang_cb.setCurrentIndex(picker.lang_cb.findData("DE"))
        picker.set_cb.setCurrentIndex(picker.set_cb.findData(de_code))
        self.assertEqual([picker.rarity_cb.itemData(i)
                          for i in range(1, picker.rarity_cb.count())], rarities)
        picker.rarity_cb.setCurrentIndex(2)
        self.assertEqual(picker.values(), (de_code, "DE", rarities[1]))
        dlg._add_print()
        self.assertEqual(dlg.table.rowCount(), 2)
        self.assertEqual(self.scalar(
            "SELECT COUNT(*) FROM collection WHERE card_id = ? AND rarity = ?",
            (cid, rarities[1])), 1)
        picker.set_cb.setCurrentIndex(0)                 # ohne Set -> keine Auswahl
        self.assertFalse(picker.rarity_cb.isEnabled())
        self.assertIsNone(picker.values()[2])

    def test_text_and_untranslated_filters(self):
        view = self.track(CollectionView(self.repo))
        view.filter_untranslated.setChecked(True)
        rows = self._data_rows(view)
        self.assertEqual(len(rows),
                         len(ydb.list_collection_cards(self.db, untranslated_only=True)))
        for r in rows:
            self.assertIn("Noch keine deutsche Übersetzung", view.table.item(r, 0).toolTip())
        view.filter_untranslated.setChecked(False)
        name = view.table.item(self._data_rows(view)[0], 0).text()
        view.filter_text.setText(name)
        view._apply_filters()                     # statt auf den Debounce-Timer zu warten
        self.assertTrue(all(name.casefold() in view.table.item(r, 0).text().casefold()
                            for r in self._data_rows(view)))
        self.assertIn("Filter:", view.summary.text())

    def test_quantity_edit_writes_through(self):
        view = self.track(CollectionView(self.repo))
        row = self._data_rows(view)[0]
        entry = view._single_entry(row)
        self.assertIsNotNone(entry, "Dev-DB: Karte mit genau einem Druck erwartet")
        view.table.item(row, 1).setData(Qt.ItemDataRole.EditRole, 9)
        self.assertEqual(self.scalar("SELECT quantity FROM collection WHERE entry_id = ?",
                                     (entry,)), 9)
        view.table.item(row, 1).setData(Qt.ItemDataRole.EditRole, 0)    # ignoriert
        self.assertEqual(self.scalar("SELECT quantity FROM collection WHERE entry_id = ?",
                                     (entry,)), 9)
        # Aufschluesselung nennt die Menge mit (Druck mit Set).
        ydb.update_collection_print(self.db, entry, "LOB-DE001", "DE")
        view._apply_filters()
        row = self._row_of(view, view._card_id_at(row))
        view.table.item(row, 1).setData(Qt.ItemDataRole.EditRole, 4)
        self.assertEqual(view.table.item(row, 2).text(), "4× LOB-DE001 (DE)")

    def test_quantity_delegate(self):
        view = self.track(CollectionView(self.repo))
        delegate = view.table.itemDelegateForColumn(1)
        row = self._data_rows(view)[0]
        index = view.table.model().index(row, 1)
        editor = delegate.createEditor(view.table.viewport(), None, index)
        self.assertIsInstance(editor, QSpinBox)
        self.assertEqual((editor.minimum(), editor.maximum()), (1, 9999))
        delegate.setEditorData(editor, index)
        self.assertEqual(editor.value(), int(index.data(Qt.ItemDataRole.EditRole)))
        editor.setValue(42)
        delegate.setModelData(editor, view.table.model(), index)
        self.assertEqual(self.scalar("SELECT quantity FROM collection WHERE entry_id = ?",
                                     (view._single_entry(row),)), 42)

    def test_remove_selected_removes_all_prints(self):
        view = self.track(CollectionView(self.repo))
        view.table.setCurrentCell(0, 0)                      # Kopfzeile
        view._remove_selected()
        self.assertEqual(self.ui.messages, [])
        cid = self.unowned_ids(1)[0]
        ydb.add_to_collection(self.db, cid, 1, set_code="A")
        ydb.add_to_collection(self.db, cid, 2, set_code="B")
        view.refresh()
        before = len(self._data_rows(view))
        view.table.setCurrentCell(self._row_of(view, cid), 0)
        self.ui.question = QMessageBox.StandardButton.No
        view._remove_selected()
        self.assertEqual(self.count("collection", "card_id = ?", (cid,)), 2)
        self.ui.question = QMessageBox.StandardButton.Yes
        # Entf auf der Tabelle (nur dort, nicht im Mengen-Editor) = Entfernen.
        self.assertEqual(view.delete_shortcut.context(), Qt.ShortcutContext.WidgetShortcut)
        view.delete_shortcut.activated.emit()
        self.assertEqual(self.ui.messages[-1][1], "Karte entfernen")
        self.assertIn("3 Exemplar(e)", self.ui.last_text())
        self.assertEqual(self.count("collection", "card_id = ?", (cid,)), 0)
        self.assertEqual(len(self._data_rows(view)), before - 1)

    def test_export_uses_active_filter(self):
        view = self.track(CollectionView(self.repo))
        view.filter_cat.setCurrentIndex(view.filter_cat.findData("trap"))
        base = os.path.join(self._dir, "sammlung")
        for selected, ext in (("Textdatei (*.txt)", ".txt"), ("Markdown (*.md)", ".md"),
                              ("PDF-Datei (*.pdf)", ".pdf"), ("CSV für Excel (*.csv)", ".csv")):
            self.ui.save_paths.append((base, selected))
            view._export()
            self.assertTrue(os.path.getsize(base + ext) > 0, ext)
            self.assertEqual(view.summary.text(), f"Sammlung exportiert nach {base + ext}")
        with open(base + ".txt", encoding="utf-8") as fh:
            text = fh.read()
        self.assertTrue(text.startswith("Sammlung — Klasse=Falle\n"))
        self.assertNotIn("== Monster", text)
        with open(base + ".csv", "rb") as fh:
            raw = fh.read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbfAnzahl;"))   # BOM fuer Excel
        traps = len(ydb.list_collection(self.db, category="trap"))
        self.assertEqual(raw.count(b"\r\n") - raw.count(b'"\r\n'), traps + 1)

    def test_detail_popup_and_hover_resolver(self):
        view = self.track(CollectionView(self.repo))
        view._open_detail(0, 0)                       # Kopfzeile: nichts
        view._open_detail(1, 1)                       # Mengenspalte: Editor statt Pop-up
        self.assertIsNone(view._detail_dialog)
        view._open_detail(1, 0)
        cid = view.table.item(1, 0).data(Qt.ItemDataRole.UserRole + 1)
        self.assertEqual(view._detail_dialog.current_id, cid)
        view._detail_dialog.close()
        view.resize(900, 600)
        view.show()
        header_rect = view.table.visualItemRect(view.table.item(0, 0))
        self.assertIsNone(view._hover_card_id(QPoint(header_rect.left() + 3,
                                                     header_rect.center().y())))
        rect = view.table.visualItemRect(view.table.item(1, 0))
        self.assertEqual(view._hover_card_id(QPoint(rect.left() + 3, rect.center().y())), cid)

    def test_without_database(self):
        view = self.track(CollectionView(CardRepository(os.path.join(self._dir, "fehlt"))))
        self.assertEqual(view.summary.text(), "Keine Datenbank vorhanden.")
        view._export()
        self.assertEqual(self.ui.titles("warning"), ["Export nicht möglich"])


# ---------------------------------------------------------------------------
# ComboView
# ---------------------------------------------------------------------------

class ComboViewTests(_ViewTestCase):
    def _view(self):
        return self.track(ComboView(self.repo))

    def test_empty_library(self):
        view = self._view()
        self.assertEqual(view.combo_list.count(), 0)
        self.assertFalse(view.editor.isEnabled())
        # Statt eines ausgegrauten Editors: Hinweis, wie man anfaengt.
        self.assertIsNot(view.editor_stack.currentWidget(), view.editor)
        self.assertIn("Keine Kombo gewählt", view.editor_stack.currentWidget().text())
        self.assertIn("Noch keine Kombos", view.combo_list.hint())
        view.search_edit.setText("gibt es nicht")
        view.refresh()
        self.assertIn("passt zu Suche", view.combo_list.hint())
        self.assertEqual([view.deck_filter_cb.itemText(i) for i in range(view.deck_filter_cb.count())],
                         ["(alle)", "(ohne Heimat-Deck)",
                          *(d["name"] for d in ydb.list_decks(self.db))])
        view.add_piece(self.main_ids(1)[0])
        self.assertEqual(self.ui.titles(), ["Keine Kombo"])

    def test_new_combo_uses_deck_filter_as_home(self):
        view = self._view()
        deck = self.own_deck()
        view.deck_filter_cb.setCurrentIndex(view.deck_filter_cb.findData(deck))
        self.ui.texts.append(("Neue Linie", True))
        view._new_combo()
        combo = ydb.get_combo(self.db, view.combo_id)
        self.assertEqual((combo["name"], combo["deck_id"]), ("Neue Linie", deck))
        self.assertTrue(view.editor.isEnabled())
        self.assertEqual(view.name_edit.text(), "Neue Linie")
        self.assertEqual(view.home_cb.currentData(), deck)

    def test_pieces_roles_boss_and_coverage(self):
        view = self._view()
        combo = ydb.create_combo(self.db, "K")
        view.refresh()
        view._select_combo(combo)
        owned = self.scalar("SELECT card_id FROM collection LIMIT 1")
        boss = self.extra_ids(1)[0]
        view.add_piece(owned)
        view.add_piece(boss)
        self.assertEqual(view.pieces.count(), 2)
        self.assertEqual(view.coll_status.text(), "1 von 2 Bausteinen im Bestand.")
        self.assertTrue(self.texts(view.coll_missing)[0].startswith("1× fehlt"))
        self.assertTrue(self.texts(view.combo_list)[0].endswith("(1/2)"))

        self.select(view.pieces, owned)
        view.role_cb.setCurrentIndex(view.role_cb.findData("starter"))
        self.assertEqual({p["card_id"]: p["role"] for p in ydb.combo_cards(self.db, combo)}[owned],
                         "starter")
        self.assertTrue(view.pieces.currentItem().text().endswith("[Starter]"))
        self.select(view.pieces, boss)
        self.assertEqual(view.role_cb.currentData(), None)     # Dropdown folgt Auswahl

        view.boss_cb.setCurrentIndex(view.boss_cb.findData(boss))
        self.assertEqual(ydb.get_combo(self.db, combo)["boss_card_id"], boss)

        self.select(view.pieces, owned)
        view._adjust_piece(+1)
        self.assertEqual({p["card_id"]: p["quantity"] for p in ydb.combo_cards(self.db, combo)}[owned], 2)
        self.select(view.pieces, owned)
        view._adjust_piece(-2)                                   # auf 0 -> entfernt
        self.select(view.pieces, boss)
        self.assertEqual(view.piece_delete_shortcut.context(),
                         Qt.ShortcutContext.WidgetShortcut)
        view.piece_delete_shortcut.activated.emit()             # Entf = Entfernen
        self.assertEqual(ydb.combo_cards(self.db, combo), [])
        self.assertEqual(view.coll_status.text(), "Noch keine Bausteine festgelegt.")
        # Boss bleibt gespeichert und bleibt waehlbar, auch ohne Baustein.
        self.assertEqual(view.boss_cb.currentData(), boss)

    def test_home_deck_and_parent_fields(self):
        view = self._view()
        main = ydb.create_combo(self.db, "Haupt")
        other = ydb.create_combo(self.db, "Andere")
        view.refresh()
        view._select_combo(other)
        deck = self.own_deck()
        view.home_cb.setCurrentIndex(view.home_cb.findData(deck))
        self.assertEqual(ydb.get_combo(self.db, other)["deck_id"], deck)
        self.assertIn("· RDA-Mitsu", view.combo_list.currentItem().text())
        view.parent_cb.setCurrentIndex(view.parent_cb.findData(main))
        self.assertEqual(ydb.get_combo(self.db, other)["parent_combo_id"], main)
        self.assertEqual(self.texts(view.combo_list), ["Haupt", "    ↳ Andere"])
        self.assertEqual(view.combo_id, other)
        view._select_combo(main)
        self.assertFalse(view.parent_cb.isEnabled())          # hat eigene Variante

    def test_new_variant(self):
        view = self._view()
        deck = self.own_deck()
        main = ydb.create_combo(self.db, "Haupt", deck_id=deck)
        view.refresh()
        view._select_combo(main)
        self.ui.texts.append(("Gegen Nibiru", True))
        view._new_variant()
        child = view.combo_id
        got = ydb.get_combo(self.db, child)
        self.assertEqual((got["parent_combo_id"], got["deck_id"]), (main, deck))
        view._new_variant()                                    # auf einer Variante
        self.assertEqual(self.ui.titles(), ["Neue Variante"])

    def test_autosave_and_lint(self):
        view = self._view()
        combo = ydb.create_combo(self.db, "K")
        view.refresh()
        view._select_combo(combo)
        view.name_edit.setText("  Umbenannt ")
        view.arch_edit.setText("Albaz")
        view.notes_edit.setPlainText("Start: A\nEnd: B")
        view.steps_edit.setPlainText("NS A\n\nfalsch hier\n")
        self.assertFalse(view.lint_label.isHidden())
        self.assertIn("Schritt 2:", view.lint_label.text())     # Leerzeilen zaehlen nicht
        self.assertTrue(view._save_timer.isActive())
        view.flush_pending()
        got = ydb.get_combo(self.db, combo)
        self.assertEqual((got["name"], got["archetype"], got["notes"]),
                         ("Umbenannt", "Albaz", "Start: A\nEnd: B"))
        self.assertEqual([s["text"] for s in ydb.combo_steps(self.db, combo)],
                         ["NS A", "falsch hier"])
        view.steps_edit.setPlainText("NS A")
        self.assertTrue(view.lint_label.isHidden())
        view.name_edit.setText("")
        view.flush_pending()
        self.assertEqual(ydb.get_combo(self.db, combo)["name"], "Unbenannt")

    def test_switching_combo_flushes_pending_input(self):
        view = self._view()
        a = ydb.create_combo(self.db, "A")
        b = ydb.create_combo(self.db, "B")
        view.refresh()
        view._select_combo(a)
        view.steps_edit.setPlainText("NS X")
        view._select_combo(b)                       # ohne auf den Timer zu warten
        self.assertEqual([s["text"] for s in ydb.combo_steps(self.db, a)], ["NS X"])
        self.assertEqual(view.steps_edit.toPlainText(), "")

    def test_token_bar_inserts_notation(self):
        view = self._view()
        combo = ydb.create_combo(self.db, "K")
        view.refresh()
        view._select_combo(combo)
        view._insert_token("NS ")
        view._insert_token("[Req: ]", back=1)
        view.steps_edit.insertPlainText("x")
        self.assertEqual(view.steps_edit.toPlainText(), "NS [Req: x]")

    def test_play_steps_and_notation_help(self):
        view = self._view()
        combo = ydb.create_combo(self.db, "K")
        view.refresh()
        view._select_combo(combo)
        view._play_steps()
        self.assertEqual(self.ui.titles(), ["Durchspielen"])
        seen = []
        self.ui.dialogs["ComboPlaybackDialog"] = lambda d: seen.append(d.pos_label.text()) or 0
        self.ui.dialogs["QDialog"] = lambda d: seen.append(d.windowTitle()) or 0
        view.steps_edit.setPlainText("NS A\nSS B")
        view._play_steps()
        view._show_notation_help()
        self.assertEqual(seen, ["Schritt 1/2", "Kombo-Notation"])

    def test_delete_with_variants_warns(self):
        view = self._view()
        main = ydb.create_combo(self.db, "Haupt")
        var = ydb.create_combo(self.db, "Var")
        ydb.set_combo_parent(self.db, var, main)
        view.refresh()
        view._select_combo(main)
        self.ui.question = QMessageBox.StandardButton.No
        view._delete_combo()
        self.assertIn("1 Variante(n)", self.ui.last_text())
        self.assertIsNotNone(ydb.get_combo(self.db, main))
        self.ui.question = QMessageBox.StandardButton.Yes
        view._delete_combo()
        self.assertIsNone(ydb.get_combo(self.db, var))
        self.assertEqual(view.combo_list.count(), 0)
        self.assertFalse(view.editor.isEnabled())

    def test_search_and_deck_filter(self):
        deck = self.own_deck()
        ydb.create_combo(self.db, "Albaz-Linie", deck_id=deck)
        ydb.create_combo(self.db, "Anderes")
        view = self._view()
        view.search_edit.setText("albaz")
        view.refresh()                               # statt Debounce-Timer
        self.assertEqual([t.split()[0] for t in self.texts(view.combo_list)], ["Albaz-Linie"])
        view.search_edit.setText("")
        view.deck_filter_cb.setCurrentIndex(view.deck_filter_cb.findData(0))
        self.assertEqual(self.texts(view.combo_list), ["Anderes"])

    def test_focus_combo_resets_filter(self):
        deck = self.own_deck()
        hidden = ydb.create_combo(self.db, "Ohne Deck")
        view = self._view()
        view.deck_filter_cb.setCurrentIndex(view.deck_filter_cb.findData(deck))
        self.assertEqual(view.combo_list.count(), 0)
        view.focus_combo(hidden)
        self.assertEqual(view.deck_filter_cb.currentIndex(), 0)
        self.assertEqual(view.combo_id, hidden)


if __name__ == "__main__":
    unittest.main()
