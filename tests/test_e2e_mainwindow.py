"""
End-to-End-Ablaeufe ueber das echte Hauptfenster (MainWindow, offscreen):
ein Benutzer-Workflow je Test, quer durch mehrere Tabs, bedient ueber die
sichtbaren Knoepfe und Callbacks; geprueft wird UI UND Datenbank.

Wie alle GUI-Tests gegen eine Temp-Kopie der Dev-DB, ohne Netz: die
YGOPRODeck-/GitHub-Antworten werden gepatcht, modale Dialoge laufen ueber
die UiStubs (tests/_support.py). restore_session bleibt aus (sonst echte
QSettings + verzoegerter GitHub-Check); die Sitzungslogik wird mit
umgeleiteten INI-Settings direkt geprueft.

    QT_QPA_PLATFORM=offscreen python -m unittest tests.test_e2e_mainwindow
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import yugioh_db as ydb
from yugioh_db import api

from tests._support import (
    HAS_QT, QtTestCase, api_payload_from_db, name_order, pump, remove_tree,
)

if HAS_QT:
    from PySide6.QtCore import QCoreApplication, QSettings, Qt
    from PySide6.QtGui import QAction
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QApplication, QDialog, QLineEdit, QListWidget, QMessageBox, QPushButton
    )

    from yugioh_gui import mainwindow, navigation, search
    from yugioh_gui.mainwindow import MainWindow

UR = 0x0100  # Qt.ItemDataRole.UserRole


class E2ETestCase(QtTestCase):
    def window(self, db_path=None) -> "MainWindow":
        w = self.track(MainWindow(db_path=db_path or self.db))
        w.resize(1200, 800)
        w.show()
        return w

    def use_deck(self, w, name: str = "RDA-Mitsu") -> int:
        """Deck in Deck-Tab und Spielfeld waehlen (wie per Dropdown) -- statt
        sich auf 'erstes Deck nach Name' zu verlassen."""
        deck = self.own_deck(name)
        w.deck_view.select_deck(deck)
        pv = w.playtest_view
        pv.deck_cb.setCurrentIndex(pv.deck_cb.findData(deck))
        self.assertEqual((w.deck_view.deck_id, pv._deck_id), (deck, deck))
        return deck

    # -- Bedienung wie ein Benutzer ------------------------------------------

    @staticmethod
    def click(widget, text: str) -> None:
        """Den Knopf mit genau dieser Beschriftung innerhalb von 'widget'
        ausloesen (wie ein Mausklick: clicked-Signal)."""
        buttons = [b for b in widget.findChildren(QPushButton) if b.text() == text]
        assert len(buttons) == 1, f"Knopf {text!r}: {len(buttons)} Treffer"
        buttons[0].click()

    @staticmethod
    def trigger(widget, text: str) -> None:
        """Den Menuepunkt mit genau dieser Beschriftung innerhalb von 'widget'
        ausloesen (Menue-Knoepfe wie „Deck ▾“, „Werkzeuge ▾“)."""
        actions = [a for a in widget.findChildren(QAction) if a.text() == text]
        assert len(actions) == 1, f"Menüpunkt {text!r}: {len(actions)} Treffer"
        assert actions[0].isEnabled(), f"Menüpunkt {text!r} deaktiviert"
        actions[0].trigger()

    @staticmethod
    def texts(listw):
        return [listw.item(i).text() for i in range(listw.count())]

    @staticmethod
    def select_data(listw, data):
        for i in range(listw.count()):
            if listw.item(i).data(UR) == data:
                listw.setCurrentRow(i)
                return listw.item(i)
        raise AssertionError(f"{data} nicht in der Liste {listw}")

    def search_and_select(self, w, card_id: int) -> None:
        sv = w.search_view
        w.tabs.setCurrentWidget(sv)
        sv.search_box.setText(self.display_name(card_id))
        QTest.keyClick(sv.search_box, Qt.Key.Key_Return)
        self.assertTrue(sv.select_card(card_id))
        self.assertEqual(w.detail.current_id, card_id)

    @staticmethod
    def chip(chips, key):
        """Filter-Chip mit diesem Schluessel (z. B. 'synchro', 'DARK')."""
        return next(c for c in chips if c.property("key") == key)

    def table_names(self, view):
        return [view.table.item(r, 0).text() for r in range(view.table.rowCount())
                if view._card_id_at(r) is not None]

    def user_data(self):
        return {t: [tuple(r) for r in self.query(f"SELECT * FROM {t} ORDER BY 1, 2")]
                for t in ("collection", "decks", "deck_cards", "card_translations",
                          "combos", "combo_cards", "combo_steps")}


class StartupTests(E2ETestCase):
    def test_first_start_of_new_version(self):
        self.set_meta("app_version", "0.8.0")     # Kopie stammt aus aelterer Version
        w = self.window()
        # Migrations-Sicherung der 0.8.0-DB vor ensure_schema, Version vermerkt.
        self.assertTrue(os.path.exists(self.db + ".bak-v0.8.0"))
        self.assertEqual(self.scalar("SELECT value FROM meta WHERE key='app_version'"),
                         ydb.APP_VERSION)
        self.assertIn(f"v{ydb.APP_VERSION}", w.windowTitle())
        self.assertEqual([w.tabs.tabText(i) for i in range(w.tabs.count())],
                         ["Suche", "Sammlung", "Deck", "Spielfeld", "Kombos", "Regelwerk",
                          "Handbuch"])
        sv = w.search_view
        self.assertEqual(sv.results.count(), 300)
        self.assertEqual(sv.count_label.text(), "300+ Treffer – Suche eingrenzen")
        self.assertEqual(sv.race_cb.count(), 1 + len(w.repo.monster_races()))
        self.assertEqual(sv.race_cb.itemText(sv.race_cb.findData("Spellcaster")), "Hexer")
        # Zweiter Start derselben Version: keine weitere Sicherung.
        os.remove(self.db + ".bak-v0.8.0")
        self.window()
        self.assertFalse(os.path.exists(self.db + ".bak-v0.8.0"))

    def test_start_without_database(self):
        missing = os.path.join(self._dir, "gibt-es-nicht.sqlite3")
        w = self.window(missing)
        self.assertEqual(self.ui.titles(), ["Datenbank fehlt"])
        self.assertEqual(w.search_view.results.count(), 0)
        self.assertEqual(w.collection_view.summary.text(), "Keine Datenbank vorhanden.")
        self.assertIn("Kein Deck ausgewählt", w.deck_view.status.text())
        for i in range(w.tabs.count()):                 # jeder Tab laesst sich oeffnen
            w.tabs.setCurrentIndex(i)
        self.assertFalse(os.path.exists(missing))       # nichts angelegt

    def test_failed_version_backup_does_not_block_start(self):
        with mock.patch.object(ydb, "migration_backup", side_effect=OSError("Platte voll")):
            w = self.window()
        self.assertEqual(self.ui.titles("warning"), ["Sicherung fehlgeschlagen"])
        self.assertIn("Platte voll", self.ui.last_text())
        self.assertEqual(w.search_view.results.count(), 300)   # App laeuft trotzdem

    def test_packaged_start_without_seed_warns(self):
        missing = os.path.join(self._dir, "fehlt.sqlite3")
        with mock.patch.object(mainwindow.sys, "frozen", True, create=True):
            self.window(missing)
        self.assertEqual(self.ui.titles("warning"), ["Datenbank fehlt"])
        self.assertIn("Kartendaten aktualisieren", self.ui.last_text())

    def test_link_monster_hit_shows_no_def(self):
        w = self.window()
        link = self.pick_ids("frame_type = 'link' AND atk IS NOT NULL")[0]
        self.search_and_select(w, link)
        sv = w.search_view
        self.assertRegex(sv.results.currentItem().text(), r"  \[ATK \d+\]$")
        self.assertIn("LINK-", w.detail.stats.text())
        self.assertNotIn("DEF", w.detail.stats.text())
        self.assertNotIn("None", w.detail.stats.text())


class SearchCollectionFlowTests(E2ETestCase):
    def test_tab_switch_back_to_search_does_not_freeze(self):
        # Regression (Treffertabelle bis 2026-10-06): Tabwechsel zurueck in
        # die Suche fror bei 300 Treffern ~10 s ein.
        import time
        from PySide6.QtWidgets import QApplication
        w = self.window()
        sv = w.search_view
        QApplication.processEvents()
        w.tabs.setCurrentWidget(w.collection_view)
        start = time.perf_counter()
        w.tabs.setCurrentWidget(sv)
        QApplication.processEvents()
        self.assertLess(time.perf_counter() - start, 3.0)
        self.assertEqual(sv.results.count(), 300)

    def test_search_add_to_collection_and_see_it_there(self):
        w = self.window()
        cid = self.pick_ids("name_de IS NOT NULL AND frame_type = 'effect' AND id NOT IN "
                            "(SELECT card_id FROM collection) AND id NOT IN "
                            "(SELECT card_id FROM deck_cards)")[0]
        name = self.display_name(cid)
        unique = self.scalar("SELECT COUNT(DISTINCT card_id) FROM collection")
        self.search_and_select(w, cid)
        self.assertEqual(w.detail.name.text(), name)
        self.assertEqual(w.detail.coll_box.title(), "Sammlung — im Bestand: 0")
        w.detail.qty.setValue(2)
        self.click(w.detail, "Hinzufügen")
        self.click(w.detail, "Hinzufügen")               # gleicher Druck -> zusammengefuehrt
        self.assertEqual(w.detail.coll_box.title(), "Sammlung — im Bestand: 4")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM collection WHERE card_id = ?", (cid,)), 1)

        # Besitz 'in meiner Sammlung' findet die Karte jetzt.
        w.search_view.owned_cb.setCurrentIndex(w.search_view.owned_cb.findData("owned"))
        w.search_view.search()
        self.assertIn(cid, w.search_view.result_ids())

        # Tabwechsel -> Sammlung zeigt die neue Karte samt Summen.
        w.tabs.setCurrentWidget(w.collection_view)
        self.assertIn(name, self.table_names(w.collection_view))
        self.assertTrue(w.collection_view.summary.text().startswith(
            f"{unique + 1} verschiedene Karten"))

        # Zweiter Druck (anderes Set) -> weiterhin EINE Zeile, Menge summiert.
        self.search_and_select(w, cid)
        w.detail.set_cb.setCurrentIndex(min(1, w.detail.set_cb.count() - 1))
        w.detail.qty.setValue(1)
        self.click(w.detail, "Hinzufügen")
        w.tabs.setCurrentWidget(w.collection_view)
        cv = w.collection_view
        rows = [r for r in range(cv.table.rowCount()) if cv._card_id_at(r) == cid]
        self.assertEqual(len(rows), 1)
        self.assertEqual(cv.table.item(rows[0], 1).data(Qt.ItemDataRole.EditRole), 5)

    def test_filters_combine(self):
        w = self.window()
        sv = w.search_view
        sv.set_kind("monster")
        self.chip(sv.frame_chips, "synchro").setChecked(True)
        self.chip(sv.frame_chips, "xyz").setChecked(True)      # ODER innerhalb
        self.chip(sv.attr_chips, "DARK").setChecked(True)      # UND zwischen
        sv.level_min.setValue(4)
        sv.level_max.setValue(8)
        sv.atk_min.setValue(2000)
        QTest.keyClick(sv.search_box, Qt.Key.Key_Return)
        ids = sv.result_ids()
        self.assertTrue(ids)
        placeholders = ",".join("?" * len(ids))
        bad = self.scalar(
            f"SELECT COUNT(*) FROM cards WHERE id IN ({placeholders}) AND NOT "
            "((frame_type LIKE 'synchro%' OR frame_type LIKE 'xyz%') AND attribute = 'DARK' "
            "AND level BETWEEN 4 AND 8 AND atk >= 2000)", ids)
        self.assertEqual(bad, 0)
        expected = self.scalar(
            "SELECT COUNT(*) FROM cards WHERE (frame_type LIKE 'synchro%' OR frame_type "
            "LIKE 'xyz%') AND attribute = 'DARK' AND level BETWEEN 4 AND 8 AND atk >= 2000")
        self.assertEqual(len(ids), min(expected, search.RESULT_LIMIT))
        self.assertIn(f"{len(ids)}", sv.count_label.text())

        # Kartenart wechseln: die Monster-Filter sind ausgeblendet und wirken nicht.
        sv.set_kind("spell")
        self.assertFalse(sv.monster_box.isVisible())
        self.assertTrue(sv.spell_box.isVisible())
        self.chip(sv.spell_chips, "Quick-Play").setChecked(True)
        sv.search()
        ids = sv.result_ids()
        self.assertTrue(ids)
        self.assertEqual(self.scalar(
            f"SELECT COUNT(*) FROM cards WHERE id IN ({','.join('?' * len(ids))}) "
            "AND NOT (type = 'Spell Card' AND race = 'Quick-Play')", ids), 0)
        # Zuruecksetzen: alles wieder 'egal' (Chips, Bereiche, Kartenart).
        self.click(w.search_view, "Filter zurücksetzen")
        self.assertEqual(sv.kind(), "all")
        self.assertFalse(any(c.isChecked() for c in sv.frame_chips + sv.spell_chips))
        self.assertIsNone(sv.filters()["kind"])
        self.assertEqual(sv.results.count(), search.RESULT_LIMIT)

    def test_passcode_and_set_number_search(self):
        w = self.window()
        sv = w.search_view
        for text in ("14558127", "RA01-DE008", "ra01-en008"):
            sv.search_box.setText(text)
            QTest.keyClick(sv.search_box, Qt.Key.Key_Return)
            self.assertEqual(sv.result_ids()[:1], [14558127], text)
        sv.results.setCurrentRow(0)
        self.assertEqual(w.detail.current_id, 14558127)
        self.assertIn("Kartennummer 14558127", w.detail.stats.text())

    def test_result_list_and_selection(self):
        w = self.window()
        sv = w.search_view
        self.chip(sv.frame_chips, "synchro").setChecked(True)   # unsichtbar: wirkt nicht
        sv.set_kind("monster")
        self.chip(sv.attr_chips, "DARK").setChecked(True)
        sv.search()
        self.assertLess(sv.results.count(), search.RESULT_LIMIT)
        # Liste wie frueher: Name + [ATK / DEF], nach Namen sortiert.
        cid = sv.result_ids()[5]
        card = w.repo.get_card(cid)
        self.assertEqual(sv.results.item(5).text(), search.result_text(card))
        self.assertIn(f"[ATK {card['atk']} / DEF {card['def']}]", sv.results.item(5).text())
        self.assertEqual(sv.results.item(5).toolTip(), card["name"])
        names = [w.repo.get_card(i)["name_de"] or w.repo.get_card(i)["name"]
                 for i in sv.result_ids()]
        self.assertEqual(names, sorted(names, key=name_order))
        # Auswahl bleibt ueber eine neue Suche erhalten.
        sv.results.setCurrentRow(5)
        self.assertEqual(w.detail.current_id, cid)
        sv.search()
        self.assertEqual(sv.current_card_id(), cid)
        # Die Detailansicht hat nur noch die Sammlung -- kein + Deck / + Kombo.
        texts = {b.text() for b in w.detail.findChildren(QPushButton)}
        self.assertIn("Hinzufügen", texts)
        self.assertFalse(texts & {"+ Deck", "+ Side", "+ als Baustein zur aktiven Kombo"})


class SearchDeckFlowTests(E2ETestCase):
    def test_build_a_deck_from_the_search_tab(self):
        w = self.window()
        w.tabs.setCurrentWidget(w.deck_view)
        self.ui.texts.append(("E2E Deck", True))
        self.click(w.deck_view, "Neues Deck")
        deck = w.deck_view.deck_id
        self.assertEqual(w.deck_view.deck_cb.currentText(), "E2E Deck")

        main, side = self.main_ids(2)
        extra = self.extra_ids(1)[0]

        def pick(card_id):
            def handler(dlg):
                dlg.search_box.setText(self.display_name(card_id))
                self.select_data(dlg.list, card_id)
                return QDialog.DialogCode.Accepted
            return handler

        dv = w.deck_view
        for _ in range(4):
            self.ui.dialogs["CardSearchDialog"] = pick(main)
            dv.add_card_dialog("main")
        self.assertEqual(self.ui.messages[-1],
                         ("information", "Deck", "Maximal 3 Kopien je Karte erreicht."))
        self.ui.dialogs["CardSearchDialog"] = pick(extra)
        dv.add_card_dialog("extra")
        self.ui.dialogs["CardSearchDialog"] = pick(side)
        dv.add_card_dialog("side")
        self.assertEqual(ydb.deck_counts(self.db, deck), {"main": 3, "extra": 1, "side": 1})
        # Detail zeigt jetzt die Bindung im Deck (ohne Bestand -> Warnung).
        self.search_and_select(w, main)
        self.assertEqual(w.detail.coll_box.title(), "Sammlung — im Bestand: 0  ·  in Decks: 3  ⚠")

        w.tabs.setCurrentWidget(w.deck_view)
        dv = w.deck_view
        self.assertEqual([dv.panels[z].title() for z in ("main", "extra", "side")],
                         ["Main Deck  (3)", "Extra Deck  (1)", "Side Deck  (1)"])
        self.assertIn("✗ Main 3 (40-60)", dv.status.text())
        self.assertIn("✗ Bestand: 5 Kopie(n) fehlen (3 Karten)", dv.status.text())

    def test_deck_roundtrip_through_files(self):
        w = self.window()
        self.use_deck(w)
        w.tabs.setCurrentWidget(w.deck_view)
        dv = w.deck_view
        src = dv.deck_id
        base = os.path.join(self._dir, "RDA-Mitsu")
        for selected in ("YGOPro-Deck (*.ydk)", "Textdatei (*.txt)", "PDF-Datei (*.pdf)",
                         "Markdown (*.md)", "CSV für Excel (*.csv)"):
            self.ui.save_paths.append((base, selected))
            self.trigger(dv, "Exportieren…")
        for ext in (".ydk", ".txt", ".pdf", ".md", ".csv"):
            self.assertGreater(os.path.getsize(base + ext), 100, ext)
        # Bestaetigung zusaetzlich unten in der Statusleiste.
        self.assertEqual(w.statusBar().currentMessage(), f"Deck exportiert nach {base}.csv")

        self.ui.open_paths.append((base + ".ydk", ""))
        self.ui.texts.append(("Reimport", True))
        self.trigger(dv, "Importieren…")
        new = dv.deck_id
        self.assertNotEqual(new, src)
        self.assertEqual(dv.deck_cb.currentText(), "Reimport")
        content = lambda d: sorted(tuple(r) for r in self.query(
            "SELECT card_id, zone, quantity FROM deck_cards WHERE deck_id = ?", (d,)))
        self.assertEqual(content(new), content(src))
        # Das neue Deck steht sofort auch im Spielfeld und im Kombo-Filter.
        w.tabs.setCurrentWidget(w.playtest_view)
        self.assertNotEqual(w.playtest_view.deck_cb.findData(new), -1)
        w.tabs.setCurrentWidget(w.combo_view)
        self.assertNotEqual(w.combo_view.deck_filter_cb.findData(new), -1)

    def test_suggestion_opens_card_and_can_be_added(self):
        w = self.window()
        self.use_deck(w)
        w.tabs.setCurrentWidget(w.deck_view)
        dv = w.deck_view
        item = next(dv.suggestion_list.item(i) for i in range(dv.suggestion_list.count())
                    if dv.suggestion_list.item(i).data(UR) is not None)
        cid = item.data(UR)
        self.assertIn(f"Korpus ({self.n_refs()} Referenz-Listen)", item.toolTip())
        dv._open_suggestion(item)                       # Doppelklick
        self.assertEqual(w.tabs.currentIndex(), 0)
        self.assertEqual(w.detail.current_id, cid)
        w.tabs.setCurrentWidget(dv)
        dv.suggestion_list.setCurrentItem(next(
            dv.suggestion_list.item(i) for i in range(dv.suggestion_list.count())
            if dv.suggestion_list.item(i).data(UR) == cid))
        self.click(dv, "Ins Deck übernehmen")
        self.assertNotIn(cid, [dv.suggestion_list.item(i).data(UR)
                               for i in range(dv.suggestion_list.count())])


class ComboFlowTests(E2ETestCase):
    def test_combo_from_deck_roles_and_fahrplan(self):
        w = self.window()
        self.use_deck(w)
        w.tabs.setCurrentWidget(w.deck_view)
        dv, cv = w.deck_view, w.combo_view
        deck = dv.deck_id

        def pick_pieces(dlg):
            dlg.name_edit.setText("E2E-Linie")
            rows = [i for i in range(dlg.list.count()) if dlg.list.item(i).data(UR)][:3]
            for i in rows:
                dlg.list.item(i).setCheckState(Qt.CheckState.Checked)
            dlg._accept()
            return dlg.result()
        self.ui.dialogs["ComboFromDeckDialog"] = pick_pieces
        self.click(dv, "Neue Kombo aus diesem Deck…")

        # Callback: Sprung in den Kombos-Tab, Kombo ist gewaehlt.
        self.assertIs(w.tabs.currentWidget(), cv)
        combo = cv.combo_id
        self.assertEqual(cv.name_edit.text(), "E2E-Linie")
        self.assertEqual(cv.home_cb.currentData(), deck)
        self.assertEqual(cv.pieces.count(), 3)
        for row, role in ((0, "starter"), (1, "starter"), (2, "extender")):
            cv.pieces.setCurrentRow(row)
            cv.role_cb.setCurrentIndex(cv.role_cb.findData(role))
        cv.steps_edit.setPlainText("NS A\nEff1 A -> Add B (Deck)")

        # Weiterer Baustein ueber '+ Baustein…' im Kombo-Editor.
        extra_piece = self.unowned_ids(1)[0]

        def pick_piece(dlg):
            dlg.search_box.setText(self.display_name(extra_piece))
            self.select_data(dlg.list, extra_piece)
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["CardSearchDialog"] = pick_piece
        self.click(cv, "+ Baustein…")
        self.assertEqual(len(ydb.combo_cards(self.db, combo)), 4)

        w.tabs.setCurrentWidget(dv)
        w.tabs.setCurrentWidget(cv)                     # refresh sichert Schritte
        self.assertEqual([s["text"] for s in ydb.combo_steps(self.db, combo)],
                         ["NS A", "Eff1 A -> Add B (Deck)"])
        self.assertTrue(cv.combo_list.currentItem().text().startswith("E2E-Linie"))

        w.tabs.setCurrentWidget(dv)
        self.assertIn("Starthand 5: ≥1 Starter", dv.consistency.text())
        self.assertIn("E2E-Linie  —  3/4", self.texts(dv.combo_list))
        line = next(dv.boss_lines.item(i) for i in range(dv.boss_lines.count())
                    if dv.boss_lines.item(i).data(UR) == combo)
        self.assertIn("E2E-Linie", line.text())
        self.assertIn("Keine Interruption-Branches", line.toolTip())
        # Der fehlende Baustein wird vorgeschlagen, mit Begruendung.
        sug = {dv.suggestion_list.item(i).data(UR): dv.suggestion_list.item(i)
               for i in range(dv.suggestion_list.count())}
        self.assertIn("in 'E2E-Linie' zusammen mit", sug[extra_piece].toolTip())

        # Doppelklick auf die Linie springt in den Kombos-Reiter der Hilfe.
        dv._open_line(line)
        self.assertEqual(dv.combo_list.currentItem().data(UR), combo)
        self.click(dv, "Fehlende Bausteine ins Deck")
        self.assertIn("E2E-Linie  —  4/4", self.texts(dv.combo_list))

    def test_variant_shows_as_resilience_in_fahrplan(self):
        w = self.window()
        self.use_deck(w)
        deck = w.deck_view.deck_id
        card = ydb.deck_cards(self.db, deck, "main")[0]["card_id"]
        main = self.seed_combo("Hauptlinie", {card: "starter"}, deck_id=deck)
        w.tabs.setCurrentWidget(w.combo_view)
        w.combo_view._select_combo(main)
        self.ui.texts.append(("Gegen Ash", True))
        self.click(w.combo_view, "Neue Variante…")
        self.assertIn("    ↳ Gegen Ash", self.texts(w.combo_view.combo_list))
        w.tabs.setCurrentWidget(w.deck_view)
        line = next(w.deck_view.boss_lines.item(i) for i in range(w.deck_view.boss_lines.count())
                    if w.deck_view.boss_lines.item(i).data(UR) == main)
        self.assertTrue(line.text().endswith("↳1"))

    def test_closing_window_saves_pending_combo_edits(self):
        w = self.window()
        combo = ydb.create_combo(self.db, "Vorher")
        w.tabs.setCurrentWidget(w.combo_view)
        w.combo_view._select_combo(combo)
        w.combo_view.name_edit.setText("Nachher")
        w.combo_view.steps_edit.setPlainText("NS A")
        self.assertTrue(w.combo_view._save_timer.isActive())   # noch nicht gespeichert
        w.close()
        self.assertEqual(ydb.get_combo(self.db, combo)["name"], "Nachher")
        self.assertEqual([s["text"] for s in ydb.combo_steps(self.db, combo)], ["NS A"])


class PracticeComboFlowTests(E2ETestCase):
    def test_practice_button_opens_board_with_companion(self):
        w = self.window()
        deck = self.own_deck()
        main = sorted(set(ydb.deck_play_lists(self.db, deck)["main"]))[:2]
        combo = self.seed_combo("E2E-Üben", {main[0]: "starter", main[1]: None},
                                deck_id=deck, steps=["NS A", "SS B"])
        w.tabs.setCurrentWidget(w.combo_view)
        w.combo_view.focus_combo(combo)
        self.assertEqual(w.combo_view.combo_id, combo)

        def start(dlg):
            self.assertEqual(dlg.start_ids(), [main[0]])        # Starter vorbelegt
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["_ComboStartDialog"] = start
        self.click(w.combo_view, "Im Spielfeld üben")
        pv = w.playtest_view
        self.assertIs(w.tabs.currentWidget(), pv)
        self.assertEqual(pv._deck_id, deck)
        self.assertEqual(pv._combo["combo_id"], combo)
        self.assertEqual(pv.game.me.hand[0].card_id, main[0])
        self.assertEqual(pv.combo_pos.text(), "Schritt 1/2")
        # Auch über das Menü „Üben ▾“ im Spielfeld.
        self.ui.dialogs["_ComboPickDialog"] = lambda dlg: (dlg._take(), dlg.result())[1]
        self.trigger(pv, "Kombo üben…")
        self.assertEqual(pv._combo["combo_id"], combo)
        self.trigger(pv, "Kombo-Begleiter beenden")
        self.assertIsNone(pv._combo)


class PlaytestRecorderFlowTests(E2ETestCase):
    def test_record_on_board_and_refine_in_combos_tab(self):
        w = self.window()
        self.use_deck(w)
        w.tabs.setCurrentWidget(w.playtest_view)
        pv = w.playtest_view
        pv.set_rule_mode("off")          # Heuristik-Recorder ohne Regel-Menues
        deck = pv._deck_id
        self.assertEqual(len(pv.game.me.hand), 5)
        self.click(pv, "● Aufzeichnen")
        first = pv.game.me.hand[0]
        pv._on_card_clicked(first)                      # aufnehmen ...
        pv._on_zone_clicked("m0")                       # ... und beschwoeren
        self.assertEqual(pv._rec_log, [f"NS {first.name}"])
        self.click(pv, "Ziehen")
        self.click(pv, "Ziehen")
        self.assertEqual(pv._rec_log[-1], "Draw 2")

        def save(dlg):
            preview = dlg.findChild(QListWidget)
            self.assertEqual(self.texts(preview), [f"1  NS {first.name}", "2  Draw 2"])
            self.assertEqual(dlg.name_edit.text(), f"{pv.deck_cb.currentText()} — neue Linie")
            dlg.name_edit.setText("Vom Spielfeld")
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["_RecordSaveDialog"] = save
        pv._finish_recording()

        cv = w.combo_view
        self.assertIs(w.tabs.currentWidget(), cv)       # Sprung zum Nachschaerfen
        combo = cv.combo_id
        got = ydb.get_combo(self.db, combo)
        self.assertEqual((got["name"], got["deck_id"]), ("Vom Spielfeld", deck))
        self.assertTrue(got["notes"].startswith("Start: "))
        self.assertIn(f"End: {first.name}", got["notes"])
        self.assertEqual(cv.steps_edit.toPlainText(), f"NS {first.name}\nDraw 2")
        self.assertEqual([p["card_id"] for p in ydb.combo_cards(self.db, combo)],
                         [first.card_id])
        self.assertFalse(pv._recording)

    def test_new_start_hand_after_deck_change(self):
        w = self.window()
        w.tabs.setCurrentWidget(w.playtest_view)
        pv = w.playtest_view
        pv.deck_cb.setCurrentIndex(pv.deck_cb.findText("Sky Striker"))
        deck = self.own_deck("Sky Striker")
        self.assertEqual(pv._deck_id, deck)
        counts = ydb.deck_counts(self.db, deck)
        self.assertEqual(len(pv.game.me.hand) + len(pv.game.me.deck), counts["main"])
        self.assertEqual(len(pv.game.me.extra), counts["extra"])
        pv.hand_size_cb.setCurrentIndex(1)
        self.click(pv, "Neue Starthand")
        self.assertEqual(len(pv.game.me.hand), 6)


class TranslationFlowTests(E2ETestCase):
    def test_own_translation_shows_everywhere_and_can_be_removed(self):
        w = self.window()
        cid = self.scalar(
            "SELECT col.card_id FROM collection col JOIN cards c ON c.id = col.card_id "
            "WHERE c.name_de IS NULL ORDER BY col.entry_id LIMIT 1")
        english = self.display_name(cid)
        before = ydb.collection_untranslated_count(self.db)
        self.search_and_select(w, cid)

        def rename(value):
            def handler(dlg):
                dlg.findChild(QLineEdit).setText(value)
                return QDialog.DialogCode.Accepted
            return handler
        self.ui.dialogs["QDialog"] = rename("E2E Übersetzung")
        self.click(w.detail, "✎ DE")
        self.assertEqual(w.detail.name.text(), "E2E Übersetzung")

        w.search_view.search_box.setText("E2E Übersetzung")
        w.search_view.search()
        self.assertEqual(w.search_view.result_ids(), [cid])
        w.tabs.setCurrentWidget(w.collection_view)
        self.assertIn("E2E Übersetzung", self.table_names(w.collection_view))
        self.assertIn(f"{before - 1} ohne deutsche Übersetzung",
                      w.collection_view.summary.text())

        self.search_and_select(w, cid)
        self.ui.dialogs["QDialog"] = rename("")
        self.click(w.detail, "✎ DE")
        self.assertEqual(w.detail.name.text(), english)
        self.assertIsNone(ydb.get_card_translation(self.db, cid))


class DataMenuFlowTests(E2ETestCase):
    """Menue 'Daten': Kartendaten-Update im Hintergrund-Thread (ohne Netz),
    Benutzerdaten sichern/wiederherstellen."""

    def test_auto_backup_menu(self):
        w = self.window()
        # Test-Instanzen (ohne restore_session) sichern nie von selbst.
        self.assertFalse(w._auto_backup_action.isChecked())
        folder = ydb.auto_backup_dir(self.db)
        self.assertFalse(os.path.exists(folder))
        w._auto_backup_action.setChecked(True)       # Einschalten sichert sofort
        pump()
        backups = ydb.list_auto_backups(self.db)
        self.assertEqual(len(backups), 1)
        self.assertTrue(w.statusBar().currentMessage().startswith(
            "Automatische Sicherung angelegt"))
        w.run_auto_backup()                          # heute schon gesichert
        pump()
        self.assertEqual(len(ydb.list_auto_backups(self.db)), 1)
        opened = []
        with mock.patch("yugioh_gui.mainwindow.QDesktopServices.openUrl", opened.append):
            w._backup_folder_action.trigger()
        self.assertEqual(os.path.normcase(opened[0].toLocalFile()),
                         os.path.normcase(folder.replace("\\", "/")))

    def test_backup_and_restore_user_data(self):
        w = self.window()
        self.use_deck(w)
        backup = os.path.join(self._dir, "sicherung.sqlite3")
        # Ungespeicherte Deck-Notiz kommt mit in die Sicherung (flush).
        w.deck_view.notes_edit.setPlainText("vor der Sicherung")
        self.ui.save_paths.append((backup, ""))
        w._backup_action.trigger()
        before = self.user_data()
        self.assertEqual(ydb.deck_notes(backup, w.deck_view.deck_id), "vor der Sicherung")
        self.assertEqual(w.statusBar().currentMessage(),
                         f"Benutzerdaten gesichert nach {backup}")

        # Danach: Deck weg, Sammlung leer.
        deck = w.deck_view.deck_id
        ydb.delete_deck(self.db, deck)
        conn = ydb._connect(self.db)
        conn.execute("DELETE FROM collection")
        conn.commit()
        conn.close()
        w.deck_view.reload_decks()

        self.ui.open_paths.append((backup, ""))
        self.ui.question = QMessageBox.StandardButton.No      # erst ablehnen
        w._restore_action.trigger()
        self.assertEqual(self.count("collection"), 0)
        text = self.ui.last_text()
        self.assertIn("Sicherung (App v", text)
        self.assertIn(f"{len(before['collection'])} Sammlungseinträge", text)
        self.assertIn("Jetzt:\n  0 Sammlungseinträge", text)

        self.ui.open_paths.append((backup, ""))
        self.ui.question = QMessageBox.StandardButton.Yes
        w._restore_action.trigger()
        self.assertEqual(self.user_data(), before)
        self.assertIn(deck, [w.deck_view.deck_cb.itemData(i)
                             for i in range(w.deck_view.deck_cb.count())])
        self.assertTrue(w.statusBar().currentMessage().startswith("Sicherung wiederhergestellt"))
        self.assertTrue(os.path.isfile(self.db + ydb.PRE_RESTORE_SUFFIX))

        # Fremde Datei: Warnung, nichts passiert.
        junk = os.path.join(self._dir, "kaputt.sqlite3")
        with open(junk, "w", encoding="utf-8") as fh:
            fh.write("x")
        self.ui.open_paths.append((junk, ""))
        w._restore_action.trigger()
        self.assertEqual(self.ui.messages[-1][:2], ("warning", "Sicherung wiederherstellen"))
        self.assertEqual(self.user_data(), before)

    def _patched_api(self, cards, de, version="999.1"):
        stack = [
            mock.patch.object(api, "fetch_all_cards", return_value=cards),
            mock.patch.object(api, "fetch_all_cards_de", return_value=de),
            mock.patch.object(api, "fetch_db_version", return_value=version),
        ]
        for p in stack:
            p.start()
            self.addCleanup(p.stop)

    def test_card_update_keeps_user_data(self):
        w = self.window()
        cards, de = api_payload_from_db(self.db)
        self._patched_api(cards, de)
        before = self.user_data()
        n_cards = self.count("cards")
        w._update_action.trigger()
        self.assertEqual(self.ui.titles("question"), ["Kartendaten aktualisieren"])
        self.assertTrue(os.path.exists(self.db + ".bak"))
        self.assertTrue(w._progress.isVisible())
        self.assertFalse(w._update_action.isEnabled())
        pump()
        self.assertFalse(w._progress.isVisible())
        self.assertTrue(w._update_action.isEnabled())
        # Erfolg nur als Statusmeldung (kein Dialog), Stand rechts unten neu.
        self.assertEqual(self.ui.titles(), ["Kartendaten aktualisieren"])
        self.assertEqual(w.statusBar().currentMessage(),
                         f"{n_cards} Karten aktualisiert (Datenbank-Version 999.1).")
        self.assertIn("Kartendaten v999.1", w._status_info.text())
        self.assertEqual(self.user_data(), before)
        self.assertEqual(w.search_view.race_cb.count(), 1 + len(w.repo.monster_races()))
        self.assertEqual(w.search_view.results.count(), 300)

    def test_broken_api_answer_changes_nothing(self):
        w = self.window()
        self._patched_api([], {})
        before = self.user_data()
        cards_before = self.scalar("SELECT COUNT(*) FROM cards WHERE name_de IS NOT NULL")
        w._update_action.trigger()
        pump()
        kind, title, text = self.ui.messages[-1]
        self.assertEqual((kind, title), ("warning", "Aktualisierung fehlgeschlagen"))
        self.assertIn("API lieferte nur 0 Karten", text)
        self.assertEqual(self.user_data(), before)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM cards WHERE name_de IS NOT NULL"),
                         cards_before)
        self.assertTrue(w._update_action.isEnabled())

    def test_update_aborts_when_backup_fails(self):
        w = self.window()
        with mock.patch.object(mainwindow.shutil, "copy", side_effect=OSError("gesperrt")):
            w._update_action.trigger()
        self.assertEqual(self.ui.messages[-1][:2], ("warning", "Kartendaten aktualisieren"))
        self.assertIn("Update abgebrochen", self.ui.last_text())
        self.assertFalse(hasattr(w, "_progress"))            # kein Update gestartet
        self.assertTrue(w._update_action.isEnabled())

    def test_declined_update_does_nothing(self):
        w = self.window()
        self.ui.question = QMessageBox.StandardButton.No
        w._update_action.trigger()
        self.assertFalse(os.path.exists(self.db + ".bak"))
        self.assertTrue(w._update_action.isEnabled())

    def test_check_for_card_updates(self):
        self.set_meta("db_version", "145.88")
        w = self.window()
        cases = [
            (None, "warning", "Keine Antwort von der YGOPRODeck-API"),
            ("145.88", "status", "Die Kartendaten sind aktuell (Version 145.88)."),
            ("146.0", "question", "Neue Kartendaten verfügbar (lokal: 145.88, online: 146.0)"),
        ]
        self.ui.question = QMessageBox.StandardButton.No
        for remote, kind, snippet in cases:
            with mock.patch.object(ydb, "fetch_db_version", return_value=remote):
                w._check_action.trigger()
                self.assertFalse(w._check_action.isEnabled())
                pump()
            if kind == "status":                      # "aktuell": nur Statusleiste
                self.assertIn(snippet, w.statusBar().currentMessage())
                self.assertEqual(len(self.ui.messages), 1)
            else:
                self.assertEqual(self.ui.messages[-1][0], kind, remote)
                self.assertIn(snippet, self.ui.messages[-1][2])
            self.assertTrue(w._check_action.isEnabled())
        self.assertFalse(os.path.exists(self.db + ".bak"))   # 'Nein' -> kein Update

    def test_check_for_app_update(self):
        w = self.window()
        news = {"version": "99.0.0", "url": "https://example.invalid/rel", "notes": "x" * 700}
        with mock.patch.object(mainwindow.QDesktopServices, "openUrl") as open_url:
            for result, kind, snippet in (
                (None, "status", f"Du nutzt die aktuelle Version (v{ydb.APP_VERSION})."),
                (news, "box", "Version 99.0.0 ist verfügbar"),
                (OSError("offline"), "warning", "Keine Antwort von GitHub (offline)"),
            ):
                effect = {"side_effect": result} if isinstance(result, Exception) \
                    else {"return_value": result}
                with mock.patch.object(ydb, "check_app_update", **effect):
                    w._app_check_action.trigger()
                    pump()
                if kind == "status":                  # "aktuell": kein Dialog
                    self.assertEqual(self.ui.messages, [])
                    self.assertEqual(w.statusBar().currentMessage(), snippet)
                else:
                    self.assertEqual(self.ui.messages[-1][0], kind)
                    self.assertIn(snippet, self.ui.messages[-1][2])
                self.assertTrue(w._app_check_action.isEnabled())
            # Lange Release-Notes werden gekuerzt; 'Spaeter' oeffnet nichts.
            self.assertIn("x" * 600 + "…", self.ui.messages[0][2])
            self.assertNotIn("x" * 601, self.ui.messages[0][2])
            open_url.assert_not_called()


class ShortcutAndViewFlowTests(E2ETestCase):
    """Tastaturkuerzel, Ansicht -> Schriftgroesse, Statusleiste und
    Tab-Icons im echten Hauptfenster."""

    def test_tab_and_search_shortcuts(self):
        w = self.window()
        w.show()
        self.assertEqual(sorted(w.shortcuts),
                         sorted([f"Ctrl+{i}" for i in range(1, 8)] + ["Ctrl+F", "Ctrl+K"]))
        w.shortcuts["Ctrl+2"].activated.emit()
        self.assertIs(w.tabs.currentWidget(), w.collection_view)
        w.shortcuts["Ctrl+F"].activated.emit()
        self.assertIs(w.focusWidget(), w.collection_view.filter_text)
        for key, view, field in (("Ctrl+1", w.search_view, w.search_view.search_box),
                                 ("Ctrl+5", w.combo_view, w.combo_view.search_edit),
                                 ("Ctrl+6", w.rulebook_view, w.rulebook_view.search)):
            w.shortcuts[key].activated.emit()
            self.assertIs(w.tabs.currentWidget(), view, key)
            w.shortcuts["Ctrl+F"].activated.emit()
            self.assertIs(w.focusWidget(), field, key)
        # Tab ohne Suchfeld (Spielfeld): Strg+F tut nichts.
        w.shortcuts["Ctrl+4"].activated.emit()
        w.shortcuts["Ctrl+F"].activated.emit()
        self.assertIs(w.tabs.currentWidget(), w.playtest_view)
        # F1 -> Handbuch.
        self.assertEqual(w._help_action.shortcut().toString(), "F1")
        w._help_action.trigger()
        self.assertIs(w.tabs.currentWidget(), w.help_view)

    def test_font_scale_menu(self):
        app = QApplication.instance()
        old_sheet = app.styleSheet()
        self.addCleanup(app.setStyleSheet, old_sheet)     # global: zuruecksetzen
        w = self.window()
        self.assertTrue(w._font_actions[1.0].isChecked())
        # Ohne restore_session wird nichts gespeichert (QSettings unberuehrt).
        settings = mock.patch.object(mainwindow, "QSettings")
        fake_settings = settings.start()
        self.addCleanup(settings.stop)
        w._font_actions[1.15].trigger()
        self.assertIn("QWidget { font-size: 11.5pt; }", app.styleSheet())
        self.assertTrue(w._font_actions[1.15].isChecked())
        self.assertEqual(w.statusBar().currentMessage(), "Schriftgröße: Groß (115 %)")
        w._bigger_action.trigger()
        self.assertTrue(w._font_actions[1.3].isChecked())
        w._bigger_action.trigger()                        # am Ende: bleibt
        self.assertTrue(w._font_actions[1.3].isChecked())
        w._smaller_action.trigger()
        self.assertTrue(w._font_actions[1.15].isChecked())
        w._normal_action.trigger()
        self.assertIn("QWidget { font-size: 10pt; }", app.styleSheet())
        fake_settings.assert_not_called()

    def test_status_bar_and_tab_icons(self):
        w = self.window()
        cards = self.scalar("SELECT COUNT(*) FROM cards")
        version = ydb.local_db_version(self.db) or "unbekannt"
        self.assertEqual(w._status_info.text(),
                         f"Kartendaten v{version} · {cards:,} Karten".replace(",", "."))
        for i in range(w.tabs.count()):
            self.assertFalse(w.tabs.tabIcon(i).isNull(), w.tabs.tabText(i))
        # Views melden ueber navigation.show_status an das Fenster.
        from yugioh_gui import navigation
        self.assertTrue(navigation.show_status("Hallo"))
        self.assertEqual(w.statusBar().currentMessage(), "Hallo")


class RulebookFlowTests(E2ETestCase):
    """Regelwerk-Tab als Sprungziel: aus der Wortlaut-Lesehilfe im Suche-Tab
    und aus dem Spielfeld-Protokoll; eigene Rulings erreichen das Spielfeld."""

    ASH = 14558127
    BONE = 25784595

    def test_wording_link_jumps_to_rulebook_chapter(self):
        from PySide6.QtCore import QUrl
        w = self.window()
        self.search_and_select(w, self.ASH)

        def follow_link(dlg):
            self.assertIn("Schnelleffekt", dlg.browser.toPlainText())
            dlg._on_link(QUrl("rulebook:kartentext"))
            return dlg.result()
        self.ui.dialogs["WordingDialog"] = follow_link
        self.click(w.detail, "Wortlaut ?")
        self.assertIs(w.tabs.currentWidget(), w.rulebook_view)
        self.assertEqual(w.rulebook_view.current_key(), "kartentext")
        self.assertIn("Doppelpunkt", w.rulebook_view.content.toPlainText())

    def test_playfield_warning_jumps_to_rulebook(self):
        w = self.window()
        self.use_deck(w)
        w.tabs.setCurrentWidget(w.playtest_view)
        pv = w.playtest_view
        self.assertEqual(pv.rule_mode, "warn")
        pv._set_phase("BP")                    # Zug 1: keine Battle Phase
        warnings = [pv.log_list.item(i) for i in range(pv.log_list.count())
                    if pv.log_list.item(i).text().startswith("⚠")]
        self.assertEqual(len(warnings), 1)
        item = warnings[0]
        self.assertIn("keine Battle Phase", item.text())
        pv._open_log_topic(item)
        self.assertIs(w.tabs.currentWidget(), w.rulebook_view)
        self.assertEqual(w.rulebook_view.current_key(), "phasen")

    def test_own_ruling_reaches_the_playfield(self):
        w = self.window()
        self.search_and_select(w, self.BONE)

        def add(dlg):
            self.ui.dialogs["_RulingEditDialog"] = lambda e: (
                e.text_edit.setPlainText("Lock gilt auch ohne Auflösung?"),
                QDialog.DialogCode.Accepted)[1]
            dlg._add()
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["CardRulingsDialog"] = add
        self.click(w.detail, "Rulings")
        self.assertEqual(w.detail.rulings_btn.text(), "Rulings (1)")
        self.use_deck(w)
        w.tabs.setCurrentWidget(w.playtest_view)
        self.assertEqual(w.playtest_view._ruling_counts.get(self.BONE), 1)


class SearchFilterFlowTests(E2ETestCase):
    def test_find_handtraps_by_wording_and_filter_tuners(self):
        w = self.window()
        sv = w.search_view
        sv.wording_cb.setCurrentIndex(sv.wording_cb.findData("handtrap"))
        sv.set_kind("monster")
        self.chip(sv.trait_chips, "tuner").setChecked(True)
        sv.search()                                 # berechnet Merkmale einmalig
        ids = sv.result_ids()
        self.assertIn(14558127, ids)                # Ash Blossom: Empfaenger + Handtrap
        self.assertNotIn(10045474, ids)             # Imperm: Handtrap, aber kein Tuner
        self.assertEqual(sv.count_label.text(), f"{len(ids)} Treffer")
        sv.race_cb.setCurrentIndex(sv.race_cb.findData("Zombie"))
        self.assertEqual(sv.race_cb.currentText(), "Zombie")
        sv.search()
        self.assertIn(14558127, sv.result_ids())
        # Archetyp per Eingabe (Gross-/Kleinschreibung egal), Unbekanntes = egal
        sv.set_kind("all")
        sv.arch_cb.setEditText("sky striker")
        self.assertEqual(sv.archetype(), "Sky Striker")
        sv.arch_cb.setEditText("gibt es nicht")
        self.assertIsNone(sv.archetype())


class CommandPaletteFlowTests(E2ETestCase):
    """Strg+K: Befehlspalette ueber Menues, „▾“-Knoepfe, Tab-Befehle und
    Karten; der Befehl laeuft im zugehoerigen Tab."""

    def _palette(self, w, query, pick):
        """Palette per Kuerzel oeffnen, 'query' tippen, Eintrag waehlen."""
        seen = {}

        def handle(dlg):
            dlg.search.setText(query)
            seen["titles"] = dlg.titles()
            seen["contexts"] = [c.context for c in dlg.shown]
            if pick is None:
                return QDialog.DialogCode.Rejected
            dlg.list.setCurrentRow(seen["titles"].index(pick))
            dlg.accept_current()
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["CommandPalette"] = handle
        w.shortcuts["Ctrl+K"].activated.emit()
        return seen

    def test_menu_action_runs_in_its_tab(self):
        w = self.window()
        deck = self.use_deck(w)
        w.tabs.setCurrentWidget(w.search_view)
        opened = []
        self.ui.dialogs["DeckStatsDialog"] = lambda d: (
            opened.append(d.deck_id), QDialog.DialogCode.Accepted)[1]
        seen = self._palette(w, "statistik", "Deck-Statistik…")
        self.assertEqual(seen["titles"][0], "Deck-Statistik…")
        self.assertIn("Deck › Werkzeuge", seen["contexts"])
        self.assertIs(w.tabs.currentWidget(), w.deck_view)
        self.assertEqual(opened, [deck])

    def test_view_command_tab_switch_and_menubar(self):
        w = self.window()
        self.use_deck(w)
        start = len(w.playtest_view.game.me.hand)
        self._palette(w, "karte ziehen", "Karte ziehen")
        self.assertIs(w.tabs.currentWidget(), w.playtest_view)
        self.assertEqual(len(w.playtest_view.game.me.hand), start + 1)
        self._palette(w, "gehe sammlung", "Gehe zu: Sammlung")
        self.assertIs(w.tabs.currentWidget(), w.collection_view)
        # Menueleiste ist dabei, der Paletten-Eintrag selbst nicht.
        seen = self._palette(w, "", None)
        self.assertIn("Auf Updates prüfen", seen["titles"])
        self.assertNotIn("Befehle suchen…", seen["titles"])
        self.assertIn("Aufdecken- & Verbannen-Rechner…", seen["titles"])

    def test_card_hits_open_details(self):
        w = self.window()
        card = self.translated_card()
        name = self.display_name(card)
        opened = []
        with mock.patch.object(w, "open_card_detail", opened.append):
            # Patch greift nur fuer neue Bindungen: Palette nimmt die Methode
            # bei jedem Oeffnen frisch vom Fenster.
            seen = self._palette(w, name, name)
        self.assertIn(name, seen["titles"])
        self.assertEqual(seen["contexts"][seen["titles"].index(name)], "Karte")
        self.assertEqual(opened, [card])
        seen = self._palette(w, "zzzz gibt es nicht", None)
        self.assertEqual(seen["titles"], [])


class ManualJumpFlowTests(E2ETestCase):
    """„?“ an Kennzahlen: Sprung in den Handbuch-Abschnitt -- im Hauptfenster
    per Tab, unter einem modalen Dialog als eigenes Fenster."""

    def test_help_button_in_deck_tab_opens_section(self):
        from PySide6.QtWidgets import QToolButton
        w = self.window()
        self.use_deck(w)
        btn = next(b for b in w.deck_view.findChildren(QToolButton)
                   if b.property("manual_topic") ==
                   "Zahlen verstehen#Starter, Handtrap, Brick")
        btn.click()
        self.assertIs(w.tabs.currentWidget(), w.help_view)
        self.assertEqual(w.help_view.current_key(), "Zahlen verstehen")
        self.assertEqual(w.help_view.content.textCursor().block().text(),
                         "Starter, Handtrap, Brick")

    def test_jump_from_modal_dialog_opens_manual_window(self):
        from yugioh_gui.manual import ManualDialog
        w = self.window()
        w.tabs.setCurrentWidget(w.deck_view)
        host = self.track(QDialog(w))
        with mock.patch.object(QApplication, "activeModalWidget",
                               staticmethod(lambda: host)):
            self.assertTrue(navigation.open_manual(
                "Zahlen verstehen#Zieh-Chancen im Spielfeld"))
        self.assertIs(w.tabs.currentWidget(), w.deck_view)   # Tab bleibt
        popups = host.findChildren(ManualDialog)
        self.assertEqual(len(popups), 1)
        self.assertEqual(popups[0].view.content.textCursor().block().text(),
                         "Zieh-Chancen im Spielfeld")
        popups[0].close()


class SessionStateTests(E2ETestCase):
    """Sitzungs-/Fensterstatus mit auf einen Temp-Ordner umgeleiteten
    INI-Settings -- die echten Einstellungen (Registry) bleiben unberuehrt."""

    def setUp(self):
        super().setUp()
        self.settings_dir = tempfile.mkdtemp(prefix="ygo_test_settings_")
        self.addCleanup(remove_tree, self.settings_dir)
        app = QCoreApplication.instance()
        old = (app.organizationName(), app.applicationName())
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                          self.settings_dir)
        app.setOrganizationName("YgoTestSuite")
        app.setApplicationName("YgoTestSuite")

        def restore():
            QSettings.setDefaultFormat(QSettings.Format.NativeFormat)
            app.setOrganizationName(old[0])
            app.setApplicationName(old[1])
        self.addCleanup(restore)

    def test_save_and_restore_roundtrip(self):
        w = self.window()
        cv = w.collection_view
        cv.filter_text.setText("Drache")
        cv.filter_cat.setCurrentIndex(cv.filter_cat.findData("monster"))
        cv.filter_untranslated.setChecked(True)
        cv.filter_in_text.setChecked(True)
        cv.filter_use.setCurrentIndex(cv.filter_use.findData("free"))
        w.deck_view.select_deck(self.own_deck("Sky Striker"))
        w.tabs.setCurrentWidget(w.deck_view)
        w.playtest_view.set_rule_mode("enforce")
        w._save_session_state()
        self.assertEqual(QSettings().format(), QSettings.Format.IniFormat)
        self.assertTrue(any(f.endswith(".ini") for _, _, files in os.walk(self.settings_dir)
                            for f in files))

        w2 = self.window()
        self.assertEqual(w2.tabs.currentIndex(), 0)
        w2._restore_session_state()
        self.assertEqual(w2.tabs.currentWidget(), w2.deck_view)
        self.assertEqual(w2.deck_view.deck_cb.currentText(), "Sky Striker")
        self.assertEqual(w2.playtest_view.rule_mode, "enforce")
        self.assertEqual(w2.playtest_view.rules_cb.currentData(), "enforce")
        cv2 = w2.collection_view
        self.assertEqual(cv2.filter_text.text(), "Drache")
        self.assertEqual(cv2.filter_cat.currentData(), "monster")
        self.assertTrue(cv2.filter_untranslated.isChecked())
        self.assertTrue(cv2.filter_in_text.isChecked())
        self.assertEqual(cv2.filter_use.currentData(), "free")
        shown = [cv2.table.item(r, 0).text() for r in range(cv2.table.rowCount())
                 if cv2._card_id_at(r) is not None]
        expected = ydb.list_collection_cards(self.db, text="Drache", category="monster",
                                             untranslated_only=True, in_text=True,
                                             usage="free")
        self.assertEqual(len(shown), len(expected))

    def test_font_scale_is_remembered(self):
        app = QApplication.instance()
        self.addCleanup(app.setStyleSheet, app.styleSheet())
        self.assertEqual(MainWindow.saved_font_scale(), 1.0)          # nichts gespeichert
        w = self.window()
        w._restore_session = True                    # wie im echten App-Lauf
        w._font_actions[1.3].trigger()
        self.assertEqual(MainWindow.saved_font_scale(), 1.3)
        QSettings().setValue("ui/font_scale", "kaputt")
        self.assertEqual(MainWindow.saved_font_scale(), 1.0)
        QSettings().setValue("ui/font_scale", 2.5)                    # keine Menue-Stufe
        self.assertEqual(MainWindow.saved_font_scale(), 1.0)

    def test_missing_link_markers_hint(self):
        w = self.window()
        self.assertGreater(ydb.link_markers_missing(self.db), 0)   # Dev-DB: alt
        with mock.patch.object(w, "_start_update") as start:
            self.ui.question = QMessageBox.StandardButton.Yes
            w._hint_missing_link_markers()
            start.assert_called_once_with(confirmed=True)
            self.ui.question = QMessageBox.StandardButton.No
            w._hint_missing_link_markers()                   # abgelehnt -> gemerkt
            asked = len(self.ui.titles("question"))
            w._hint_missing_link_markers()                   # fragt nicht mehr
            self.assertEqual(len(self.ui.titles("question")), asked)
            self.assertEqual(start.call_count, 1)
        self.assertEqual(self.ui.titles("question"), ["Kartendaten unvollständig"] * 2)
        self.assertIn("Link-Pfeile", self.ui.messages[0][2])

    def test_card_data_hint_asks_again_for_a_new_gap(self):
        # Wer frueher nur die Link-Pfeile abgelehnt hat (alter Schluessel),
        # wird zu den neu fehlenden Typzeilen trotzdem einmal gefragt.
        QSettings().setValue("hints/link_markers_declined", True)
        w = self.window()
        self.assertGreater(ydb.card_data_gaps(self.db)["typeline"], 0)
        self.ui.question = QMessageBox.StandardButton.No
        with mock.patch.object(w, "_start_update") as start:
            w._hint_missing_link_markers()
            w._hint_missing_link_markers()                   # jetzt gemerkt
            start.assert_not_called()
        self.assertEqual(self.ui.titles("question"), ["Kartendaten unvollständig"])
        self.assertIn("Typzeilen", self.ui.last_text())
        self.assertEqual(sorted(QSettings().value("hints/card_data_declined", type=list)),
                         ["link_markers", "typeline"])

    def test_tab_is_restored_by_title_and_legacy_index(self):
        w = self.window()
        w.tabs.setCurrentWidget(w.rulebook_view)
        w._save_session_state()
        self.assertEqual(QSettings().value("ui/tab"), "Regelwerk")
        w2 = self.window()
        w2._restore_session_state()
        self.assertIs(w2.tabs.currentWidget(), w2.rulebook_view)
        QSettings().setValue("ui/tab", 2)          # Stand vor dem Regelwerk-Tab
        w3 = self.window()
        w3._restore_session_state()
        self.assertIs(w3.tabs.currentWidget(), w3.deck_view)
        QSettings().setValue("ui/tab", 5)          # alter Index des Handbuchs
        w4 = self.window()
        w4._restore_session_state()
        self.assertEqual(w4.tabs.tabText(w4.tabs.currentIndex()), "Handbuch")

    def test_restore_with_empty_settings_keeps_defaults(self):
        w = self.window()
        w._restore_session_state()
        self.assertEqual(w.tabs.currentIndex(), 0)
        self.assertEqual(w.deck_view.deck_cb.currentText(), ydb.list_decks(self.db)[0]["name"])
        self.assertEqual(w.collection_view.filter_text.text(), "")
        self.assertEqual(w.playtest_view.rule_mode, "warn")


class ShoppingAndCardLinkFlowTests(E2ETestCase):
    def test_shopping_list_from_deck_tab(self):
        w = self.window()
        cid = self.unowned_ids(1)[0]
        deck = ydb.create_deck(self.db, "Wunschdeck")
        ydb.add_card_to_deck(self.db, deck, cid, count=2)
        w.tabs.setCurrentWidget(w.deck_view)
        w.deck_view.reload_decks()
        w.deck_view.select_deck(deck)
        base = os.path.join(self._dir, "einkauf")

        def check(dlg):
            self.assertEqual(dlg.deck_cb.currentData(), deck)    # aktuelles Deck
            ids = [dlg.table.item(r, 0).data(UR) for r in range(dlg.table.rowCount())]
            self.assertIn(cid, ids)
            self.assertIn("fehlende Kopie", dlg.summary.text())
            self.ui.save_paths.append((base, "CSV für Excel (*.csv)"))
            dlg._export()
            dlg._open_card(ids.index(cid), 0)        # Doppelklick -> Kartendetails
            return QDialog.DialogCode.Accepted
        self.ui.dialogs["ShoppingListDialog"] = check
        self.trigger(w.deck_view, "Einkaufsliste…")
        with open(base + ".csv", encoding="utf-8-sig") as fh:
            self.assertTrue(fh.read().startswith("Fehlt;Name;"))
        self.assertTrue(w._card_dialog.isVisible())
        self.assertEqual(w._card_dialog.current_id, cid)
        w._card_dialog.close()

    def test_rulebook_card_link_opens_details(self):
        from PySide6.QtCore import QUrl
        w = self.window()
        w.tabs.setCurrentWidget(w.rulebook_view)
        w.rulebook_view.show_section("kartentext")
        w.rulebook_view._on_link(QUrl("card:14558127"))
        self.assertTrue(w._card_dialog.isVisible())
        self.assertEqual(w._card_dialog.current_id, 14558127)
        self.assertIs(w.tabs.currentWidget(), w.rulebook_view)  # Tab bleibt
        w._card_dialog.close()



class BanlistFlowTests(E2ETestCase):
    def test_update_banlist_from_menu(self):
        w = self.window()
        deck = self.use_deck(w)
        card = ydb.deck_cards(self.db, deck, "main")[0]["card_id"]
        filler = [r[0] for r in self.query(
            "SELECT id FROM cards WHERE id != ? ORDER BY id LIMIT 40", (card,))]
        bl = {cid: "Forbidden" for cid in filler}
        bl[card] = "Forbidden"
        real = ydb.refresh_banlist
        seen = []

        def dialog(dlg):
            self.assertIn("Noch keine Banliste", dlg.info.text())
            with mock.patch.object(ydb, "refresh_banlist",
                                   side_effect=lambda db: real(db, bl)):
                dlg.update_btn.click()
                pump()
            seen.append(dlg.visible_ids())
            return 0
        self.ui.dialogs["BanlistDialog"] = dialog
        self.trigger(w, "TCG-Banliste…")
        self.assertEqual(len(seen[0]), 41)
        self.assertIn("verboten (TCG)", w.deck_view.status.text())
        self.assertIn("TCG-Banliste aktualisiert: 41 neu", w.statusBar().currentMessage())
        # Fehlschlag: Warnung, Liste bleibt.
        with mock.patch.object(ydb, "refresh_banlist", side_effect=RuntimeError("kaputt")):
            self.trigger(w, "Banliste aktualisieren (TCG)")
            pump()
        self.assertIn("Banliste nicht aktualisiert", self.ui.titles("warning"))
        self.assertEqual(len(ydb.banlist_status(self.db)), 41)


if __name__ == "__main__":
    unittest.main()
