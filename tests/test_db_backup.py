"""
Datenschicht: Benutzerdaten sichern/wiederherstellen (yugioh_db.backup).
Gegen eine Temp-Kopie der Dev-DB -- Sicherung und Wiederherstellung
laufen nur in Temp-Ordnern.
"""

from __future__ import annotations

import datetime
import os
import sqlite3
import unittest

import yugioh_db as ydb

from tests._support import DevDbTestCase


class BackupTests(DevDbTestCase):
    def target(self, name: str = "sicherung.sqlite3") -> str:
        return os.path.join(self._dir, name)

    def test_backup_roundtrip_restores_user_data(self):
        deck = self.own_deck()
        before = ydb.inspect_backup(self.db)
        path = ydb.create_backup(self.db, self.target())
        self.assertTrue(os.path.isfile(path))
        self.assertFalse(os.path.exists(path + ".tmp"))
        self.assertEqual(ydb.inspect_backup(path), before)

        # Danach aendern: Deck weg, Notiz, neue Kombo.
        ydb.delete_deck(self.db, deck)
        self.seed_combo("Nachher", {self.main_ids()[0]: "starter"})
        self.assertNotEqual(ydb.inspect_backup(self.db), before)

        pre = ydb.restore_backup(self.db, path)
        self.assertEqual(pre, self.db + ydb.PRE_RESTORE_SUFFIX)
        self.assertEqual(ydb.inspect_backup(self.db), before)
        self.assertIn(deck, [d["deck_id"] for d in ydb.list_decks(self.db)])
        # Die Vor-Sicherung haelt den Stand direkt vor dem Wiederherstellen.
        self.assertEqual(ydb.inspect_backup(pre)["combos"], 1)
        self.assertNotIn(deck, [d["deck_id"] for d in ydb.list_decks(pre)])

    def test_summary_counts_match_tables(self):
        info = ydb.inspect_backup(self.db)
        self.assertEqual(info["collection"], self.count("collection"))
        self.assertEqual(info["decks"], self.count("decks", "kind IS NULL"))
        self.assertEqual(info["reference_decks"], self.count("decks", "kind = 'reference'"))
        self.assertEqual(info["translations"], self.count("card_translations"))
        self.assertEqual(info["cards"], self.count("cards"))
        self.assertEqual(info["db_version"], ydb.local_db_version(self.db))

    def test_foreign_files_are_rejected_and_db_stays(self):
        before = ydb.inspect_backup(self.db)
        text = self.target("notiz.sqlite3")
        with open(text, "w", encoding="utf-8") as fh:
            fh.write("keine Datenbank")
        other = self.target("fremd.sqlite3")
        conn = sqlite3.connect(other)
        conn.execute("CREATE TABLE irgendwas (x)")
        conn.commit()
        conn.close()
        for path, snippet in ((text, "keine SQLite"), (other, "es fehlen"),
                              (self.target("fehlt.sqlite3"), "existiert nicht")):
            with self.assertRaises(ValueError) as ctx:
                ydb.restore_backup(self.db, path)
            self.assertIn(snippet, str(ctx.exception))
        self.assertEqual(ydb.inspect_backup(self.db), before)
        self.assertFalse(os.path.exists(self.db + ydb.PRE_RESTORE_SUFFIX))
        with self.assertRaises(ValueError):
            ydb.restore_backup(self.db, self.db)       # sich selbst

    def test_old_backup_is_migrated(self):
        """Eine Sicherung aus der Zeit vor den Side-Plaenen bekommt Tabellen
        und Spalten beim Wiederherstellen nachgeruestet."""
        path = ydb.create_backup(self.db, self.target())
        conn = sqlite3.connect(path)
        conn.execute("DROP TABLE side_plan_cards")
        conn.execute("DROP TABLE side_plans")
        conn.execute("ALTER TABLE decks DROP COLUMN notes")
        conn.commit()
        conn.close()
        ydb.restore_backup(self.db, path)
        deck = self.own_deck()
        plan = ydb.create_side_plan(self.db, deck, "Nach Migration")
        ydb.set_deck_notes(self.db, deck, "geht wieder")
        self.assertEqual(ydb.deck_notes(self.db, deck), "geht wieder")
        self.assertEqual([p["plan_id"] for p in ydb.list_side_plans(self.db, deck)], [plan])



class AutoBackupTests(DevDbTestCase):
    def folder(self):
        return os.path.join(self._dir, "auto")

    def test_interval_and_pruning(self):
        day = datetime.date(2026, 1, 1)
        made = []
        for offset in range(0, 70, 3):           # alle 3 Tage versucht
            path = ydb.auto_backup(self.db, folder=self.folder(), interval_days=7,
                                   keep=3, today=day + datetime.timedelta(offset))
            if path:
                made.append(path)
        # Nur alle >= 7 Tage eine neue Sicherung (Tag 0, 9, 18, ...).
        dates = [datetime.date.fromisoformat(os.path.basename(p)[5:15]) for p in made]
        self.assertTrue(all((b - a).days >= 7 for a, b in zip(dates, dates[1:])))
        kept = ydb.list_auto_backups(self.db, self.folder())
        self.assertEqual([b["date"] for b in kept], sorted(dates, reverse=True)[:3])
        self.assertEqual(ydb.inspect_backup(kept[0]["path"])["collection"],
                         ydb.inspect_backup(self.db)["collection"])

    def test_foreign_files_survive_pruning(self):
        os.makedirs(self.folder())
        mine = os.path.join(self.folder(), "meine-sicherung.sqlite3")
        open(mine, "w").close()
        for offset in (0, 10, 20):
            ydb.auto_backup(self.db, folder=self.folder(), keep=1,
                            today=datetime.date(2026, 1, 1) + datetime.timedelta(offset))
        self.assertTrue(os.path.exists(mine))
        self.assertEqual(len(ydb.list_auto_backups(self.db, self.folder())), 1)

    def test_default_folder_next_to_db_and_no_backup_without_user_data(self):
        self.assertEqual(ydb.auto_backup_dir(self.db),
                         os.path.join(os.path.dirname(os.path.abspath(self.db)),
                                      ydb.AUTO_BACKUP_DIR))
        path = ydb.auto_backup(self.db)
        self.assertTrue(path and os.path.dirname(path) == ydb.auto_backup_dir(self.db))
        self.assertIsNone(ydb.auto_backup(self.db))          # heute schon gesichert
        empty = os.path.join(self._dir, "leer.sqlite3")
        ydb.ensure_schema(empty)
        self.assertIsNone(ydb.auto_backup(empty, folder=self.folder()))
        self.assertIsNone(ydb.auto_backup(os.path.join(self._dir, "fehlt.sqlite3")))


if __name__ == "__main__":
    unittest.main()
