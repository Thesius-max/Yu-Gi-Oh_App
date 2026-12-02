"""Benutzerdaten sichern und wiederherstellen (Menue 'Daten').

Gesichert wird die ganze SQLite-Datei ueber die Backup-API von sqlite3:
konsistent auch bei offenen Verbindungen und ohne Kenntnis einzelner
Tabellen -- neue Benutzer-Tabellen sind automatisch dabei. Die Kartendaten
reisen mit, damit eine Sicherung fuer sich allein lauffaehig ist (nach dem
Wiederherstellen ggf. Kartendaten aktualisieren).
"""

from __future__ import annotations

import contextlib
import datetime
import os
import re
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
    ("wishlist", "wishlist", ""),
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


# -- Automatische Sicherung ----------------------------------------------------

AUTO_BACKUP_DIR = "Sicherungen"
AUTO_BACKUP_PREFIX = "auto-"
AUTO_BACKUP_INTERVAL_DAYS = 7
AUTO_BACKUP_KEEP = 5
_AUTO_RE = re.compile(r"^auto-(\d{4}-\d{2}-\d{2})\.sqlite3$")


def auto_backup_dir(db_path: str) -> str:
    """Ordner der automatischen Sicherungen: 'Sicherungen' neben der DB."""
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), AUTO_BACKUP_DIR)


def list_auto_backups(db_path: str, folder: Optional[str] = None) -> list[dict]:
    """Automatische Sicherungen, neueste zuerst: [{'path', 'date'}]."""
    folder = folder or auto_backup_dir(db_path)
    out = []
    with contextlib.suppress(FileNotFoundError):
        for name in os.listdir(folder):
            m = _AUTO_RE.match(name)
            if not m:
                continue
            try:
                day = datetime.date.fromisoformat(m.group(1))
            except ValueError:
                continue
            out.append({"path": os.path.join(folder, name), "date": day})
    out.sort(key=lambda b: b["date"], reverse=True)
    return out


def _has_user_data(db_path: str) -> bool:
    conn = sqlite3.connect(f"file:{_uri_path(db_path)}?mode=ro", uri=True)
    try:
        for table in ("collection", "decks", "combos", "card_translations",
                      "card_rulings", "wishlist"):
            try:
                if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    return True
            except sqlite3.OperationalError:
                pass
        return False
    finally:
        conn.close()


def auto_backup(db_path: str, folder: Optional[str] = None,
                interval_days: int = AUTO_BACKUP_INTERVAL_DAYS,
                keep: int = AUTO_BACKUP_KEEP,
                today: Optional[datetime.date] = None) -> Optional[str]:
    """Automatische Sicherung, hoechstens alle interval_days Tage: schreibt
    'auto-JJJJ-MM-TT.sqlite3' in den Sicherungsordner und behaelt nur die
    juengsten 'keep' automatischen Sicherungen (eigene, von Hand angelegte
    Dateien dort bleiben unangetastet). Ohne Benutzerdaten keine Sicherung.
    Rueckgabe: Pfad der neuen Sicherung oder None (nicht faellig)."""
    if not os.path.exists(db_path) or not _has_user_data(db_path):
        return None
    today = today or datetime.date.today()
    folder = folder or auto_backup_dir(db_path)
    existing = list_auto_backups(db_path, folder)
    if existing and (today - existing[0]["date"]).days < interval_days:
        return None
    os.makedirs(folder, exist_ok=True)
    target = create_backup(
        db_path, os.path.join(folder, f"{AUTO_BACKUP_PREFIX}{today.isoformat()}.sqlite3"))
    for old in list_auto_backups(db_path, folder)[max(keep, 1):]:
        with contextlib.suppress(OSError):
            os.remove(old["path"])
    return target
