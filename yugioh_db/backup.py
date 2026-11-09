"""Benutzerdaten sichern und wiederherstellen (Menue 'Daten').

Gesichert wird die ganze SQLite-Datei ueber die Backup-API von sqlite3:
konsistent auch bei offenen Verbindungen und ohne Kenntnis einzelner
Tabellen -- neue Benutzer-Tabellen sind automatisch dabei. Die Kartendaten
reisen mit, damit eine Sicherung fuer sich allein lauffaehig ist (nach dem
Wiederherstellen ggf. Kartendaten aktualisieren).
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
from typing import Optional
from urllib.parse import quote as _quote

from .schema import ensure_schema

# Tabellen, an denen eine Datei als App-Datenbank erkannt wird.
_REQUIRED_TABLES = ("meta", "decks", "collection")

# Kennzahlen der Zusammenfassung: (Schluessel, Tabelle, Bedingung).
_SUMMARY_COUNTS = (
    ("collection", "collection", ""),
    ("decks", "decks", "WHERE kind IS NULL"),
    ("reference_decks", "decks", "WHERE kind = 'reference'"),
    ("combos", "combos", ""),
    ("rulings", "card_rulings", ""),
    ("translations", "card_translations", ""),
    ("cards", "cards", ""),
)

PRE_RESTORE_SUFFIX = ".bak-vor-wiederherstellung"


def _copy_db(src_path: str, dest_path: str) -> None:
    """Kopiert src nach dest per sqlite3-Backup (dest wird ueberschrieben)."""
    src = sqlite3.connect(src_path)
    try:
        dest = sqlite3.connect(dest_path)
        try:
            src.backup(dest)
        finally:
            dest.close()
    finally:
        src.close()


def create_backup(db_path: str, target: str) -> str:
    """Schreibt eine Sicherung der DB nach target (atomar ueber eine
    Temp-Datei daneben). Rueckgabe: target."""
    tmp = f"{target}.tmp"
    with contextlib.suppress(FileNotFoundError):
        os.remove(tmp)
    try:
        _copy_db(db_path, tmp)
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise
    return target


def inspect_backup(path: str) -> dict:
    """Zusammenfassung einer Sicherung (oder der aktuellen DB):
    {'app_version', 'db_version', 'collection', 'decks', 'reference_decks',
    'combos', 'rulings', 'translations', 'cards'}. Fehlende Tabellen zaehlen
    0 (alte Sicherungen). ValueError, wenn die Datei keine App-Datenbank ist."""
    if not os.path.isfile(path):
        raise ValueError("Die Datei existiert nicht.")
    try:
        # Nur lesen: eine fremde Datei darf nicht veraendert werden.
        conn = sqlite3.connect(f"file:{_uri_path(path)}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise ValueError(f"Keine lesbare Datenbank ({exc}).") from exc
    try:
        try:
            tables = {
                r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'")
            }
        except sqlite3.DatabaseError as exc:
            raise ValueError("Die Datei ist keine SQLite-Datenbank.") from exc
        missing = [t for t in _REQUIRED_TABLES if t not in tables]
        if missing:
            raise ValueError(
                "Die Datei ist keine Sicherung dieser App "
                f"(es fehlen: {', '.join(missing)}).")
        info: dict = {}
        for key in ("app_version", "db_version"):
            row = conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            info[key] = row[0] if row else None
        columns = {r[1] for r in conn.execute("PRAGMA table_info(decks)")}
        for key, table, where in _SUMMARY_COUNTS:
            if "kind" in where and "kind" not in columns:
                # Sehr alte DB ohne Korpus: alle Decks sind eigene.
                if key == "reference_decks":
                    table = None
                where = ""
            info[key] = (conn.execute(
                f"SELECT COUNT(*) FROM {table} {where}").fetchone()[0]
                if table in tables else 0)
        return info
    finally:
        conn.close()


def _uri_path(path: str) -> str:
    """Pfad fuer eine file:-URI (Windows-Laufwerke, Sonderzeichen)."""
    return _quote(os.path.abspath(path).replace("\\", "/"), safe="/:")


def restore_backup(db_path: str, source: str) -> Optional[str]:
    """Ersetzt die DB durch die Sicherung source. Vorher wird die aktuelle DB
    nach <db>.bak-vor-wiederherstellung gesichert; danach migriert
    ensure_schema aeltere Sicherungen. Rueckgabe: Pfad der Vor-Sicherung
    (None, wenn es noch keine DB gab). ValueError bei ungueltiger Quelle --
    dann bleibt die DB unveraendert."""
    inspect_backup(source)
    if os.path.abspath(source) == os.path.abspath(db_path):
        raise ValueError("Die Sicherung ist die aktuelle Datenbank selbst.")
    pre = None
    if os.path.exists(db_path):
        pre = create_backup(db_path, db_path + PRE_RESTORE_SUFFIX)
    _copy_db(source, db_path)
    ensure_schema(db_path)
    return pre
