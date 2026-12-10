"""Basis der Datenschicht: Ablageorte, SQLite-Verbindungen, Schema.

Unterste Schicht des Pakets -- importiert keine anderen yugioh_db-Module.
Hier leben die Pfad-Konstanten (DEFAULT_DB, IMAGE_DIR), das komplette DDL
(SCHEMA), die Verbindungs-Helfer (_connect/_conn) und die idempotente
Schema-Pflege (ensure_schema/_migrate).
"""

from __future__ import annotations

import contextlib
import functools
import os
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import Optional

APP_DIR_NAME = "YugiohSammlung"


def _app_data_dir() -> Path:
    """Plattformueblicher, beschreibbarer Ort fuer Nutzerdaten (nur stdlib,
    damit diese Datei Qt-frei bleibt). Wird fuer den gepackten Build genutzt."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    d = Path(base) / APP_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


# Im gepackten Zustand (PyInstaller setzt sys.frozen) liegen DB und Bilder im
# Nutzerordner -- das Bundle selbst ist u.U. schreibgeschuetzt/fluechtig.
# Im Entwicklungsbetrieb bleibt es beim relativen Pfad (eigene Test-DB).
if getattr(sys, "frozen", False):
    _DATA_DIR = _app_data_dir()
    DEFAULT_DB = str(_DATA_DIR / "yugioh.sqlite3")
    IMAGE_DIR = str(_DATA_DIR / "card_images")
else:
    DEFAULT_DB = "yugioh.sqlite3"
    IMAGE_DIR = "card_images"


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS cards (
    id          INTEGER PRIMARY KEY,   -- passcode der Karte
    name        TEXT NOT NULL,
    name_de     TEXT,                  -- deutscher Name (NULL wenn keine Übersetzung)
    type        TEXT,                  -- z.B. "Effect Monster", "Spell Card"
    frame_type  TEXT,                  -- z.B. "effect", "spell", "xyz"
    description TEXT,                   -- Kartentext (englisch)
    desc_de     TEXT,                  -- Kartentext (deutsch, NULL wenn keine Übersetzung)
    atk         INTEGER,
    def         INTEGER,
    level       INTEGER,               -- Level / Rank
    race        TEXT,                  -- Typ-Linie bzw. Spell/Trap-Art
    attribute   TEXT,                  -- LIGHT, DARK, ...
    archetype   TEXT,
    scale       INTEGER,               -- Pendulum-Skala (sonst NULL)
    link_value  INTEGER,               -- Link-Wert (sonst NULL)
    link_markers TEXT,                 -- Link-Pfeile, kommagetrennt wie die
                                       -- API ('Top,Bottom-Left'; sonst NULL)
    wording_flags TEXT,                -- Wortlaut-Merkmale ',quick,handtrap,'
                                       -- (abgeleitet, cards.ensure_wording_flags)
    typeline    TEXT                   -- Typzeile wie auf der Karte, kommagetrennt
                                       -- wie die API ('Dragon,Synchro,Effect')
);

CREATE INDEX IF NOT EXISTS idx_cards_type      ON cards(type);
CREATE INDEX IF NOT EXISTS idx_cards_attribute ON cards(attribute);
CREATE INDEX IF NOT EXISTS idx_cards_archetype ON cards(archetype);
CREATE INDEX IF NOT EXISTS idx_cards_level     ON cards(level);

-- Eine Karte erscheint in vielen Sets; daher eigene Tabelle.
CREATE TABLE IF NOT EXISTS card_sets (
    card_id   INTEGER NOT NULL REFERENCES cards(id),
    set_name  TEXT,
    set_code  TEXT,
    rarity    TEXT
);
CREATE INDEX IF NOT EXISTS idx_card_sets_card ON card_sets(card_id);

-- Banliste je Format (Referenzdaten, vorerst nur 'tcg'): Forbidden /
-- Limited / Semi-Limited; Karten ohne Eintrag sind unbeschraenkt.
CREATE TABLE IF NOT EXISTS card_banlist (
    card_id INTEGER NOT NULL REFERENCES cards(id),
    format  TEXT NOT NULL,
    status  TEXT NOT NULL,
    PRIMARY KEY (card_id, format)
);

-- Volltextsuche ueber Name + Kartentext (deutsch + englisch).
CREATE VIRTUAL TABLE IF NOT EXISTS cards_fts USING fts5(
    name, description, name_de, desc_de, content='cards', content_rowid='id'
);

-- DEIN Bestand: was du besitzt. Getrennt von der Referenz.
CREATE TABLE IF NOT EXISTS collection (
    entry_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id   INTEGER NOT NULL REFERENCES cards(id),
    quantity  INTEGER NOT NULL DEFAULT 1,
    set_code  TEXT,          -- welcher Druck (optional)
    rarity    TEXT,          -- Seltenheit des Drucks (Secret Rare ...)
    edition   TEXT,          -- 1st Edition / Unlimited ...
    condition TEXT,          -- NM, LP, ...
    language  TEXT,
    notes     TEXT
);
CREATE INDEX IF NOT EXISTS idx_collection_card ON collection(card_id);

-- Wunschliste: Karten, die du haben willst (unabhaengig von Decks).
-- quantity = so viele Kopien willst du insgesamt besitzen.
CREATE TABLE IF NOT EXISTS wishlist (
    card_id  INTEGER PRIMARY KEY REFERENCES cards(id),
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    notes    TEXT,
    added    TEXT
);

-- Eigene DE-Uebersetzungen fuer Karten, bei denen die API keine (oder eine
-- falsche) liefert. Benutzerdaten: build_database wendet sie nach jedem
-- Karten-UPSERT wieder auf cards an, damit sie Updates ueberleben.
CREATE TABLE IF NOT EXISTS card_translations (
    card_id  INTEGER PRIMARY KEY REFERENCES cards(id),
    name_de  TEXT,
    desc_de  TEXT
);

-- Eigene Rulings je Karte (Benutzerdaten): Notiz + Quelle. Ueberlebt
-- Daten-Updates, weil cards nie geloescht, nur per UPSERT aktualisiert wird.
CREATE TABLE IF NOT EXISTS card_rulings (
    ruling_id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id   INTEGER NOT NULL REFERENCES cards(id),
    text      TEXT NOT NULL,
    source    TEXT,
    created   TEXT
);
CREATE INDEX IF NOT EXISTS idx_card_rulings_card ON card_rulings(card_id);

-- Decks und ihre Karten (Main/Extra/Side).
-- kind='reference' markiert importierte Meta-Listen (Korpus fuer den
-- Synergie-Graphen); NULL = eigenes Deck. source = Herkunft (Turnier/URL/
-- Spieler), format_date = Stand der Liste (ISO yyyy-mm-dd, fuer die
-- Alterung der Co-Occurrence-Gewichte). Referenz-Decks binden keinen
-- Bestand und erscheinen nicht in der normalen Deck-Auswahl.
CREATE TABLE IF NOT EXISTS decks (
    deck_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    kind        TEXT,
    source      TEXT,
    format_date TEXT
);

CREATE TABLE IF NOT EXISTS deck_cards (
    deck_id   INTEGER NOT NULL REFERENCES decks(deck_id) ON DELETE CASCADE,
    card_id   INTEGER NOT NULL REFERENCES cards(id),
    zone      TEXT NOT NULL CHECK (zone IN ('main', 'extra', 'side')),
    quantity  INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (deck_id, card_id, zone)
);
CREATE INDEX IF NOT EXISTS idx_deck_cards_deck ON deck_cards(deck_id);

-- Side-Plaene je Deck (Matchup): welche Side-Karten rein, welche Main/Extra-
-- Karten raus. Beratend -- side_plan_check meldet Unstimmigkeiten, nichts
-- wird erzwungen; der Deck-Inhalt selbst bleibt unveraendert.
CREATE TABLE IF NOT EXISTS side_plans (
    plan_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id  INTEGER NOT NULL REFERENCES decks(deck_id) ON DELETE CASCADE,
    name     TEXT NOT NULL,
    notes    TEXT
);
CREATE TABLE IF NOT EXISTS side_plan_cards (
    plan_id   INTEGER NOT NULL REFERENCES side_plans(plan_id) ON DELETE CASCADE,
    card_id   INTEGER NOT NULL REFERENCES cards(id),
    direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    quantity  INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (plan_id, card_id, direction)
);

-- Kombo-Bibliothek: eigene Guides aus Bausteinen (Karten) und Schritten.
CREATE TABLE IF NOT EXISTS combos (
    combo_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    archetype    TEXT,
    notes        TEXT,
    boss_card_id INTEGER REFERENCES cards(id),  -- Zielmonster der Kombo (optional)
    -- Heimat-Deck: nur eine Verknuepfung (Filter/Komfort), KEIN Besitz --
    -- jede Kombo bleibt gegen jedes Deck abgleichbar (Bibliothek-Prinzip).
    deck_id      INTEGER REFERENCES decks(deck_id) ON DELETE SET NULL,
    -- Variante/Verzweigung: zeigt auf die Hauptlinie (Interruption-Branch).
    -- NULL = eigenstaendige Hauptlinie. Struktur bewusst zweistufig
    -- (Hauptlinie -> Varianten). Nur Hauptlinien zaehlen in Abdeckung,
    -- Vorschlaegen, Synergie und Fahrplan; Varianten sind Dokumentation.
    -- ON DELETE CASCADE: mit der Hauptlinie verschwinden ihre Branches.
    parent_combo_id INTEGER REFERENCES combos(combo_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS combo_cards (
    combo_id  INTEGER NOT NULL REFERENCES combos(combo_id) ON DELETE CASCADE,
    card_id   INTEGER NOT NULL REFERENCES cards(id),
    quantity  INTEGER NOT NULL DEFAULT 1,
    role      TEXT,   -- starter | extender | payoff | handtrap (NULL = uneingestuft)
    PRIMARY KEY (combo_id, card_id)
);

CREATE TABLE IF NOT EXISTS combo_steps (
    combo_id  INTEGER NOT NULL REFERENCES combos(combo_id) ON DELETE CASCADE,
    step_no   INTEGER NOT NULL,
    text      TEXT NOT NULL,
    PRIMARY KEY (combo_id, step_no)
);
"""


def _casefold(value):
    """SQL-Funktion casefold(x): SQLites LIKE/lower() sind nur fuer ASCII
    case-insensitiv -- 'über' faende sonst 'Über…' nicht."""
    return value.casefold() if isinstance(value, str) else value


_SORT_FOLD = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"})


@functools.lru_cache(maxsize=65536)
def name_sort_key(value: Optional[str]) -> str:
    """Sortier-Schluessel fuer Kartennamen nach deutscher Telefonbuch-Art
    light (DIN 5007-1): Gross/klein egal, Ae/Oe/Ue wie A/O/U, ss fuer ß,
    Akzente entfernt. Ohne ihn sortiert SQLite byteweise -- 'Übelschar'
    landete hinter 'Z', 'Zündster' hinter 'Zweiköpfiger'."""
    if not value:
        return ""
    s = value.casefold().translate(_SORT_FOLD)
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _sortkey(value):
    """SQL-Funktion sortkey(x) -- siehe name_sort_key. Bewusst Funktion statt
    Collation (ein Aufruf je Zeile statt je Vergleich) und nie in DDL/Index:
    Verbindungen ohne Registrierung koennten sonst nicht mehr schreiben."""
    return name_sort_key(value) if isinstance(value, str) else value


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.create_function("casefold", 1, _casefold, deterministic=True)
    conn.create_function("sortkey", 1, _sortkey, deterministic=True)
    return conn


def _like_contains(text: str) -> str:
    r"""LIKE-Muster 'enthaelt text' (casefold, %/_/\ escaped). Gehoert zu
    SQL der Form  casefold(spalte) LIKE ? ESCAPE '\'  -- sonst wirken
    '%' und '_' in der Eingabe als Platzhalter."""
    esc = (text.strip().casefold()
           .replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_"))
    return f"%{esc}%"


@contextlib.contextmanager
def _conn(db_path: str):
    """Verbindung als Kontextmanager: schliesst zuverlaessig, auch bei
    Fehlern. Ersetzt das wiederkehrende try/finally-Geruest -- das explizite
    conn.commit() bleibt in den schreibenden Funktionen stehen (klare
    Trennung lesend/schreibend, unveraenderte Semantik: ohne commit gehen
    Aenderungen beim Schliessen verloren)."""
    conn = _connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """Ruestet Spalten nach, die juenger sind als die Tabelle selbst
    (CREATE TABLE IF NOT EXISTS ergaenzt keine Spalten). Idempotent.
    Vorhandene Spalten werden per PRAGMA ermittelt statt Fehler zu schlucken
    -- ein 'database is locked' darf nicht als 'Spalte existiert' gelten."""
    existing: dict[str, set[str]] = {}
    for table, col, decl in (
        ("cards", "name_de", "TEXT"),
        ("cards", "desc_de", "TEXT"),
        ("cards", "link_markers", "TEXT"),
        ("cards", "wording_flags", "TEXT"),
        ("cards", "typeline", "TEXT"),
        ("combos", "boss_card_id", "INTEGER REFERENCES cards(id)"),
        ("combos", "deck_id", "INTEGER REFERENCES decks(deck_id) ON DELETE SET NULL"),
        ("combos", "parent_combo_id",
         "INTEGER REFERENCES combos(combo_id) ON DELETE CASCADE"),
        ("combo_cards", "role", "TEXT"),
        ("decks", "kind", "TEXT"),
        ("decks", "source", "TEXT"),
        ("decks", "format_date", "TEXT"),
        ("decks", "notes", "TEXT"),
        ("collection", "rarity", "TEXT"),
    ):
        if table not in existing:
            existing[table] = {
                r[1] for r in conn.execute(f"PRAGMA table_info({table})")
            }
        if col not in existing[table]:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            existing[table].add(col)


# Abgeleitete Sichten auf die Benutzerdaten -- zusammen mit owned_sql/
# bound_sql/free_sql darunter die EINE Stelle fuer die Regeln
# „Bestand je Karte“, „von eigenen Decks gebunden“ (Referenz-Decks binden
# nichts) und „frei verfuegbar“ (Bestand > max(gebunden, Wunsch)). Werden bei
# jedem ensure_schema neu angelegt (DROP + CREATE): so greifen geaenderte
# Definitionen auch in bestehenden DBs, und decks.kind existiert schon
# (_migrate laeuft vorher).
VIEWS = """
DROP VIEW IF EXISTS free_cards;
DROP VIEW IF EXISTS bound_per_card;
DROP VIEW IF EXISTS owned_per_card;
DROP VIEW IF EXISTS own_deck_cards;
-- Karten-Zeilen der EIGENEN Decks (Referenz-Decks binden keinen Bestand)
-- mit Deckname; ohne Aggregat, SQLite loest die Sicht in die Abfrage auf.
CREATE VIEW own_deck_cards AS
    SELECT dc.deck_id, dc.card_id, dc.zone, dc.quantity, d.name AS deck_name
    FROM deck_cards dc JOIN decks d ON d.deck_id = dc.deck_id
    WHERE d.kind IS NULL;
CREATE VIEW owned_per_card AS
    SELECT card_id, SUM(quantity) AS owned
    FROM collection GROUP BY card_id;
CREATE VIEW bound_per_card AS
    SELECT card_id, SUM(quantity) AS bound
    FROM own_deck_cards GROUP BY card_id;
CREATE VIEW free_cards AS
    SELECT o.card_id, o.owned,
           COALESCE(b.bound, 0) AS bound,
           COALESCE(w.quantity, 0) AS wish,
           o.owned - MAX(COALESCE(b.bound, 0), COALESCE(w.quantity, 0)) AS free
    FROM owned_per_card o
    LEFT JOIN bound_per_card b ON b.card_id = o.card_id
    LEFT JOIN wishlist w ON w.card_id = o.card_id
    WHERE o.owned > MAX(COALESCE(b.bound, 0), COALESCE(w.quantity, 0));
"""


def owned_sql(card_col: str) -> str:
    """SQL-Ausdruck: Kopien im Bestand (alle Drucke) fuer die Karten-id in
    'card_col'. Gleiche Regel wie die Sicht owned_per_card, aber als
    korrelierte Abfrage auf die indizierte Tabelle -- je Zeile deutlich
    schneller als ein Lookup in die aggregierende Sicht (Test prueft die
    Gleichheit)."""
    return (f"(SELECT COALESCE(SUM(col.quantity), 0) FROM collection col "
            f"WHERE col.card_id = {card_col})")


def bound_sql(card_col: str) -> str:
    """SQL-Ausdruck: Kopien in allen EIGENEN Decks (Referenz-Decks binden
    nichts) -- gleiche Regel wie bound_per_card, korreliert wie owned_sql."""
    return (f"(SELECT COALESCE(SUM(od.quantity), 0) FROM own_deck_cards od "
            f"WHERE od.card_id = {card_col})")


def free_sql(card_col: str) -> str:
    """SQL-Bedingung: Karte ist frei verfuegbar (free_cards)."""
    return f"{card_col} IN (SELECT card_id FROM free_cards)"


def ensure_schema(db_path: str = DEFAULT_DB) -> None:
    """Legt fehlende Tabellen an (idempotent). Auch fuer bestehende DBs,
    damit nachgeruestete Tabellen wie decks/deck_cards vorhanden sind."""
    with _conn(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.commit()
        _migrate(conn)
        conn.commit()
        conn.executescript(VIEWS)
        conn.commit()
        # Ausdrucks-Index fuer die Anzeige-Namens-Sortierung (Browse-Leersuche
        # sortiert ueber 14k+ Karten nach COALESCE(name_de, name)). Bewusst
        # NACH _migrate -- auf alten DBs existiert name_de erst dann.
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cards_disp_name "
            "ON cards(COALESCE(name_de, name))"
        )
        conn.commit()


def local_db_version(db_path: str = DEFAULT_DB) -> Optional[str]:
    """Lokal gespeicherte Datenbankversion (None, wenn unbekannt)."""
    with _conn(db_path) as conn:
        try:
            row = conn.execute(
                "SELECT value FROM meta WHERE key='db_version';"
            ).fetchone()
            return row["value"] if row else None
        except sqlite3.OperationalError:
            return None
