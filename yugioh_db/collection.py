"""Bestand (Sammlung): Eintraege, Filter, Statistiken, Set-Auswahl.

Gespeichert wird **je Druck** (Karte + Set/Edition/Zustand/Sprache);
identische Drucke werden zusammengefuehrt statt dupliziert
(add_to_collection und update_collection_print, NULL-sicherer Abgleich per
IS). Angezeigt und exportiert wird **je Karte** (list_collection_cards):
eine Karte ist eine Zeile, die Drucke schluesseln nur die Menge auf
(prints_summary). Set-Codes kennt die API nur englisch; localize_set_code
schreibt sie fuer deutsche Drucke um (RA01-EN008 -> RA01-DE008).
"""

from __future__ import annotations

import html
import re
import sqlite3
from typing import Optional

from .cards import card_class_sql, collection_class
from .schema import _conn, _like_contains, free_sql, name_sort_key, owned_sql


# ---------------------------------------------------------------------------
# Bestand (Sammlung)
# ---------------------------------------------------------------------------

def add_to_collection(
    db_path: str,
    card_id: int,
    quantity: int = 1,
    *,
    set_code: Optional[str] = None,
    edition: Optional[str] = None,
    condition: Optional[str] = None,
    language: Optional[str] = None,
    notes: Optional[str] = None,
    rarity: Optional[str] = None,
) -> int:
    """Druck in den Bestand legen. Ein identischer Druck (Karte, Set,
    Seltenheit, Edition, Zustand, Sprache) wird aufgestockt statt
    dupliziert."""
    with _conn(db_path) as conn:
        entry_id = _add_print(conn, card_id, quantity, set_code=set_code,
                              edition=edition, condition=condition,
                              language=language, notes=notes, rarity=rarity)
        conn.commit()
        return entry_id


def add_many_to_collection(db_path: str, items) -> int:
    """Mehrere Karten in EINER Transaktion in den Bestand (z. B. „Gekauft“
    aus der Einkaufsliste): items = [(card_id, Anzahl), ...], jeweils als
    Druck ohne Set (identische Drucke werden aufgestockt). Rueckgabe:
    Kopien gesamt."""
    total = 0
    with _conn(db_path) as conn:
        for card_id, quantity in items:
            if quantity > 0:
                _add_print(conn, card_id, quantity)
                total += quantity
        conn.commit()
    return total


def _clean(value) -> Optional[str]:
    """Leere/Leerraum-Angaben eines Drucks als NULL speichern."""
    if value is None:
        return None
    return str(value).strip() or None


def _add_print(conn: sqlite3.Connection, card_id: int, quantity: int, *,
               set_code=None, edition=None, condition=None, language=None,
               notes=None, rarity=None) -> int:
    """add_to_collection auf einer offenen Verbindung (ohne commit) -- auch
    fuer den CSV-Import, der viele Drucke in einer Transaktion schreibt."""
    set_code, edition, condition, language, rarity = (
        _clean(v) for v in (set_code, edition, condition, language, rarity))
    notes = _clean(notes)
    # Identischen Druck zusammenfuehren (IS vergleicht NULL-sicher), statt
    # einen zweiten Eintrag anzulegen.
    existing = conn.execute(
        """SELECT entry_id, notes FROM collection
           WHERE card_id = ? AND set_code IS ? AND rarity IS ?
             AND edition IS ? AND condition IS ? AND language IS ?""",
        (card_id, set_code, rarity, edition, condition, language),
    ).fetchone()
    if existing:
        merged = existing["notes"]
        if notes and notes not in (merged or ""):
            merged = "; ".join(n for n in (merged, notes) if n)
        conn.execute(
            "UPDATE collection SET quantity = quantity + ?, notes = ? "
            "WHERE entry_id = ?",
            (quantity, merged, existing["entry_id"]),
        )
        return existing["entry_id"]
    cur = conn.execute(
        """INSERT INTO collection
           (card_id, quantity, set_code, rarity, edition, condition,
            language, notes)
           VALUES (?,?,?,?,?,?,?,?)""",
        (card_id, quantity, set_code, rarity, edition, condition,
         language, notes),
    )
    return cur.lastrowid


def set_collection_notes(db_path: str, entry_id: int, notes: Optional[str]) -> None:
    """Notiz eines Drucks setzen (leer = keine). Die Notiz gehoert nicht zur
    Identitaet eines Drucks -- es wird nie zusammengefuehrt."""
    with _conn(db_path) as conn:
        conn.execute("UPDATE collection SET notes = ? WHERE entry_id = ?",
                     (_clean(notes), entry_id))
        conn.commit()


# Edition und Zustand eines Drucks: gespeichert wird das Kuerzel (so steht es
# auch in der Drucke-Aufschluesselung), die Auswahl zeigt den Langnamen.
PRINT_EDITIONS = (("1st", "1st Edition"), ("Unl", "Unlimited"),
                  ("LE", "Limited Edition"))
PRINT_CONDITIONS = (("MT", "Mint"), ("NM", "Near Mint"), ("EX", "Excellent"),
                    ("GD", "Good"), ("LP", "Light Played"), ("PL", "Played"),
                    ("PO", "Poor"))


# Sprachen eines Drucks (collection.language): Schluessel -> Anzeige.
PRINT_LANGUAGES = (("DE", "Deutsch"), ("EN", "Englisch"))
_REGION = {"DE": ("DE", "G"), "EN": ("EN", "E")}   # neuer / alter EU-Code
_CODE_RE = re.compile(r"^([A-Z0-9]+)-(EN|DE|E|G)(?=\d|[A-Z]\d)", re.I)


def localize_set_code(code: Optional[str], language: Optional[str]) -> Optional[str]:
    """Set-Code in die Region einer Sprache umschreiben: 'DE' macht aus
    RA01-EN008 -> RA01-DE008 und aus dem alten EU-Code PSV-E088 -> PSV-G088,
    'EN' umgekehrt. Codes ohne Regionskennung (PSV-088) und unbekannte
    Sprachen bleiben unveraendert."""
    if not code or language not in _REGION:
        return code
    m = _CODE_RE.match(code)
    if not m:
        return code
    region = m.group(2).upper()
    new = _REGION[language][0] if region in ("EN", "DE") else _REGION[language][1]
    return f"{m.group(1)}-{new}{code[m.end():]}"


def card_set_choices(db_path: str, card_id: int) -> list[dict]:
    """Bekannte Sets einer Karte als [{'code', 'name'}] -- je Set-Code
    einmal (Seltenheiten zusammengefasst), nach Set-Name sortiert. Namen
    werden entschaerft (aeltere Kartendaten enthalten noch '&apos;')."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            "SELECT set_code, MIN(set_name) AS set_name FROM card_sets "
            "WHERE card_id = ? AND set_code IS NOT NULL AND set_code != '' "
            "GROUP BY set_code",
            (card_id,),
        ).fetchall()
    out = [{"code": r["set_code"], "name": html.unescape(r["set_name"] or "")}
           for r in rows]
    out.sort(key=lambda s: (s["name"].casefold(), s["code"]))
    return out


def card_set_rarities(db_path: str, card_id: int,
                      set_code: Optional[str]) -> list[str]:
    """Seltenheiten, in denen es die Karte in diesem Set gibt (aus den
    Kartendaten; deutsche Codes werden auf die englischen abgebildet).
    Ohne Set: alle Seltenheiten der Karte."""
    with _conn(db_path) as conn:
        if set_code and set_code.strip():
            rows = conn.execute(
                "SELECT DISTINCT rarity FROM card_sets WHERE card_id = ? "
                "AND set_code = ? AND rarity IS NOT NULL AND rarity != ''",
                (card_id, localize_set_code(set_code.strip().upper(), "EN")),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT DISTINCT rarity FROM card_sets WHERE card_id = ? "
                "AND rarity IS NOT NULL AND rarity != ''", (card_id,),
            ).fetchall()
    return sorted((r["rarity"] for r in rows), key=str.casefold)


# Gaengige Kuerzel der Seltenheiten (wie bei Haendlern ueblich); Unbekanntes
# erscheint ausgeschrieben.
RARITY_SHORT = {
    "Common": "C",
    "Short Print": "SP",
    "Rare": "R",
    "Super Rare": "SR",
    "Ultra Rare": "UR",
    "Secret Rare": "ScR",
    "Ultimate Rare": "UtR",
    "Ghost Rare": "GR",
    "Gold Rare": "GUR",
    "Premium Gold Rare": "PGR",
    "Prismatic Secret Rare": "PScR",
    "Platinum Secret Rare": "PlScR",
    "Quarter Century Secret Rare": "QCScR",
    "Starlight Rare": "StR",
    "Collector's Rare": "CR",
    "Starfoil Rare": "SFR",
    "Mosaic Rare": "MSR",
    "Shatterfoil Rare": "SHR",
}


def rarity_short(rarity: Optional[str]) -> str:
    """Kurzform einer Seltenheit ('Secret Rare' -> 'ScR'), sonst der Name."""
    if not rarity:
        return ""
    return RARITY_SHORT.get(rarity, rarity)


_KEEP = object()


def update_collection_print(
    db_path: str, entry_id: int, set_code: Optional[str],
    language: Optional[str], rarity=_KEEP, edition=_KEEP, condition=_KEEP,
) -> int:
    """Set, Sprache, Seltenheit, Edition und Zustand eines Sammlungseintrags
    aendern (rarity/edition/condition weggelassen = unveraendert). Entsteht
    dadurch ein Druck, den es schon gibt (Karte, Set, Seltenheit, Edition,
    Zustand, Sprache gleich),
    werden die Eintraege zusammengefuehrt: Mengen addiert, Notizen
    verbunden, der geaenderte Eintrag geloescht. Rueckgabe: die entry_id des
    verbleibenden Eintrags."""
    set_code = (set_code or "").strip() or None
    language = (language or "").strip() or None
    with _conn(db_path) as conn:
        cur = conn.execute(
            "SELECT * FROM collection WHERE entry_id = ?", (entry_id,)
        ).fetchone()
        if cur is None:
            raise ValueError(f"Sammlungseintrag {entry_id} nicht gefunden.")
        rarity = _clean(cur["rarity"] if rarity is _KEEP else rarity)
        edition = _clean(cur["edition"] if edition is _KEEP else edition)
        condition = _clean(cur["condition"] if condition is _KEEP else condition)
        twin = conn.execute(
            """SELECT entry_id, quantity, notes FROM collection
               WHERE card_id = ? AND set_code IS ? AND rarity IS ?
                 AND edition IS ? AND condition IS ? AND language IS ?
                 AND entry_id != ?""",
            (cur["card_id"], set_code, rarity, edition, condition, language,
             entry_id),
        ).fetchone()
        if twin is None:
            conn.execute(
                "UPDATE collection SET set_code = ?, language = ?, rarity = ?, "
                "edition = ?, condition = ? WHERE entry_id = ?",
                (set_code, language, rarity, edition, condition, entry_id),
            )
            result = entry_id
        else:
            notes = "; ".join(n for n in (twin["notes"], cur["notes"])
                              if n and n.strip()) or None
            conn.execute(
                "UPDATE collection SET quantity = ?, notes = ? WHERE entry_id = ?",
                (twin["quantity"] + cur["quantity"], notes, twin["entry_id"]),
            )
            conn.execute("DELETE FROM collection WHERE entry_id = ?", (entry_id,))
            result = twin["entry_id"]
        conn.commit()
        return result


# Set-Nummer wie auf der Karte (RA01-DE008, LOB-001, L5DD-ENC09).
_SET_CODE_RE = re.compile(r"^[A-Za-z0-9]{2,5}-(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{3,6}$")
# Set-Kuerzel ohne Nummer: mit Buchstaben UND Ziffer (RA01, L5DD) -- reines
# "Ash" bleibt eine Namenssuche; reine Buchstaben-Kuerzel gehen mit
# Bindestrich ("LOB-", so setzt es auch die Set-Uebersicht).
_SET_PREFIX_RE = re.compile(r"^(?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{2,5}$")
_SET_PREFIX_DASH_RE = re.compile(r"^[A-Za-z0-9]{2,5}-$")


def is_set_code(text: str) -> bool:
    """Volle Set-Nummer wie auf der Karte (RA01-DE008, LOB-001)."""
    return bool(_SET_CODE_RE.match(text.strip()))


def _collection_text_clause(text: str, in_text: bool) -> tuple[str, list]:
    """WHERE-Teil der Sammlungs-Textsuche -- **je Karte** (c.id), nie je
    Druck: Name de/en, Passcode (nur Ziffern), Set-Nummer oder Set-Kuerzel
    (eigene Drucke + Sets der Kartendaten; DE-Codes werden auf die
    englischen der Kartendaten abgebildet), optional der Kartentext."""
    text = text.strip()
    if _SET_PREFIX_DASH_RE.match(text):
        # "LON-" (so setzt es die Set-Uebersicht): reine Set-Abfrage --
        # sonst faende der Name "Babylon-…" mit.
        prefix = text[:-1].upper()
        return ("(c.id IN (SELECT card_id FROM collection WHERE UPPER(set_code) LIKE ?) "
                "OR c.id IN (SELECT card_id FROM card_sets WHERE set_code LIKE ?))",
                [prefix + "-%", prefix + "-%"])
    like = _like_contains(text)
    parts = ["casefold(c.name) LIKE ? ESCAPE '\\'",
             "casefold(c.name_de) LIKE ? ESCAPE '\\'"]
    args: list = [like, like]
    if text.isascii() and text.isdigit():
        parts.append("c.id = ?")
        args.append(int(text))
    if is_set_code(text):
        parts.append("c.id IN (SELECT card_id FROM collection "
                     "WHERE casefold(set_code) = ?)")
        parts.append("c.id IN (SELECT card_id FROM card_sets WHERE set_code = ?)")
        args += [text.casefold(), localize_set_code(text.upper(), "EN")]
    elif _SET_PREFIX_RE.match(text):
        prefix = text.upper()
        parts.append("c.id IN (SELECT card_id FROM collection "
                     "WHERE UPPER(set_code) LIKE ?)")
        parts.append("c.id IN (SELECT card_id FROM card_sets WHERE set_code LIKE ?)")
        args += [prefix + "-%", prefix + "-%"]
    if in_text:
        parts.append("casefold(c.desc_de) LIKE ? ESCAPE '\\'")
        parts.append("casefold(c.description) LIKE ? ESCAPE '\\'")
        args += [like, like]
    return "(" + " OR ".join(parts) + ")", args


# Verwendungs-Filter der Sammlung (je Karte; Regeln in den Sichten des
# Schemas: frei = Bestand > max(eigene Decks, Wunsch), Referenz-Decks
# binden nichts).
_USAGE_SQL = {
    "free": free_sql("c.id"),
    "in_decks": "c.id IN (SELECT card_id FROM bound_per_card)",
    "wish": "EXISTS (SELECT 1 FROM wishlist w WHERE w.card_id = c.id)",
}
COLLECTION_USAGE = (
    ("free", "frei verfügbar"),
    ("in_decks", "in eigenen Decks"),
    ("wish", "auf der Wunschliste"),
)


def list_collection(
    db_path: str,
    text: Optional[str] = None,
    category: Optional[str] = None,
    attribute: Optional[str] = None,
    archetype: Optional[str] = None,
    untranslated_only: bool = False,
    in_text: bool = False,
    usage: Optional[str] = None,
    card_id: Optional[int] = None,
) -> list[sqlite3.Row]:
    """Bestandseintraege mit Kartenname -- ein Eintrag (Druck) pro Zeile,
    alphabetisch (name_sort_key). Optional gefiltert: text (Name de/en,
    Passcode, Set-Nummer/-Kuerzel; mit in_text auch der Kartentext),
    category (card_category-Wert 'monster'/'spell'/'trap'/'other' oder
    collection_class-Wert 'main_monster'/'extra_monster'), attribute,
    archetype, untranslated_only (name_de IS NULL), usage (COLLECTION_USAGE:
    'free' = mehr Kopien als eigene Decks binden, 'in_decks' = in einem
    eigenen Deck, 'wish' = auf der Wunschliste), card_id (nur die Drucke
    einer Karte -- per Index statt den ganzen Bestand). Alle Filter wirken je
    Karte -- es fallen nie einzelne Drucke einer passenden Karte weg."""
    sql = """SELECT col.entry_id, col.card_id, c.name, c.name_de, c.type,
                    c.frame_type, c.attribute, c.archetype,
                    col.quantity, col.set_code, col.rarity, col.edition,
                    col.condition, col.language, col.notes
             FROM collection col
             JOIN cards c ON c.id = col.card_id"""
    where, args = [], []
    if text and text.strip():
        clause, clause_args = _collection_text_clause(text, in_text)
        where.append(clause)
        args += clause_args
    if untranslated_only:
        where.append("c.name_de IS NULL")
    if attribute:
        where.append("c.attribute = ?")
        args.append(attribute)
    if archetype:
        where.append("c.archetype = ?")
        args.append(archetype)
    if category:
        cls = card_class_sql("c")
        if category == "monster":
            where.append(f"({cls}) IN ('main_monster', 'extra_monster')")
        else:
            where.append(f"({cls}) = ?")
            args.append(category)
    if usage in _USAGE_SQL:
        where.append(_USAGE_SQL[usage])
    if card_id is not None:
        where.append("col.card_id = ?")
        args.append(card_id)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += (" ORDER BY sortkey(COALESCE(c.name_de, c.name)), "
            "COALESCE(c.name_de, c.name), col.entry_id")
    with _conn(db_path) as conn:
        return conn.execute(sql, args).fetchall()


def collection_distinct(db_path: str, column: str) -> list[str]:
    """Vorhandene Werte einer Kartenspalte im eigenen Bestand (fuer Filter)."""
    if column not in ("attribute", "archetype", "race", "type"):
        raise ValueError(f"Unerwartete Spalte: {column}")
    with _conn(db_path) as conn:
        rows = conn.execute(
            f"""SELECT DISTINCT c.{column} AS v
                FROM collection col JOIN cards c ON c.id = col.card_id
                WHERE c.{column} IS NOT NULL ORDER BY v"""
        ).fetchall()
        return [r["v"] for r in rows]


def set_collection_quantity(db_path: str, entry_id: int, quantity: int) -> None:
    """Setzt die Menge eines Eintrags. quantity <= 0 entfernt den Eintrag."""
    with _conn(db_path) as conn:
        if quantity <= 0:
            conn.execute("DELETE FROM collection WHERE entry_id = ?", (entry_id,))
        else:
            conn.execute(
                "UPDATE collection SET quantity = ? WHERE entry_id = ?",
                (quantity, entry_id),
            )
        conn.commit()


def remove_collection_copies(db_path: str, amounts: dict[int, int]) -> int:
    """Kopien aus dem Bestand nehmen (Tausch/Verkauf): {entry_id: Anzahl}
    in einer Transaktion; ein Druck, der auf 0 faellt, verschwindet.
    Rueckgabe: tatsaechlich entfernte Kopien."""
    removed = 0
    with _conn(db_path) as conn:
        for entry_id, n in amounts.items():
            if n <= 0:
                continue
            row = conn.execute("SELECT quantity FROM collection WHERE entry_id = ?",
                               (entry_id,)).fetchone()
            if row is None:
                continue
            take = min(int(n), row["quantity"])
            removed += take
            if take >= row["quantity"]:
                conn.execute("DELETE FROM collection WHERE entry_id = ?", (entry_id,))
            else:
                conn.execute("UPDATE collection SET quantity = quantity - ? "
                             "WHERE entry_id = ?", (take, entry_id))
        conn.commit()
    return removed


def list_collection_cards(
    db_path: str,
    text: Optional[str] = None,
    category: Optional[str] = None,
    attribute: Optional[str] = None,
    archetype: Optional[str] = None,
    untranslated_only: bool = False,
    in_text: bool = False,
    usage: Optional[str] = None,
) -> list[dict]:
    """Bestand **je Karte** (gleiche Filter wie list_collection): eine
    Karte ist ein Eintrag mit Gesamtmenge; 'prints' enthaelt die einzelnen
    Drucke (Bestandseintraege), 'cls' die collection_class. Reihenfolge
    wie list_collection (alphabetisch)."""
    cards: dict[int, dict] = {}
    for r in list_collection(db_path, text, category, attribute, archetype,
                             untranslated_only=untranslated_only,
                             in_text=in_text, usage=usage):
        card = cards.get(r["card_id"])
        if card is None:
            card = cards[r["card_id"]] = {
                "card_id": r["card_id"], "name": r["name"],
                "name_de": r["name_de"], "type": r["type"],
                "frame_type": r["frame_type"],
                "cls": collection_class(r["type"], r["frame_type"]),
                "attribute": r["attribute"], "archetype": r["archetype"],
                "quantity": 0, "prints": [],
            }
        card["quantity"] += r["quantity"]
        card["prints"].append(r)
    return list(cards.values())


def print_label(entry) -> str:
    """Kurzbezeichnung eines Drucks: 'RA01-DE008 (DE, ScR, 1st, NM)' bzw.
    'ohne Set'."""
    rarity = rarity_short(entry["rarity"]) if "rarity" in entry.keys() else ""
    details = [d for d in (entry["language"], rarity, entry["edition"],
                           entry["condition"]) if d]
    label = entry["set_code"] or "ohne Set"
    return label + (f" ({', '.join(details)})" if details else "")


def prints_summary(prints) -> str:
    """Aufschluesselung der Menge nach Drucken, z. B.
    '2× RA01-DE008 (DE) · 3× ohne Set'. Leer, wenn es nur einen Druck ohne
    jede Angabe gibt (dann sagt die Menge schon alles)."""
    if len(prints) == 1 and print_label(prints[0]) == "ohne Set":
        return ""
    return " · ".join(f"{p['quantity']}× {print_label(p)}" for p in prints)


def remove_collection_card(db_path: str, card_id: int) -> None:
    """Entfernt alle Drucke einer Karte aus dem Bestand."""
    with _conn(db_path) as conn:
        conn.execute("DELETE FROM collection WHERE card_id = ?", (card_id,))
        conn.commit()


def remove_collection_entry(db_path: str, entry_id: int) -> None:
    """Entfernt einen Bestandseintrag vollstaendig."""
    with _conn(db_path) as conn:
        conn.execute("DELETE FROM collection WHERE entry_id = ?", (entry_id,))
        conn.commit()


def collection_stats(db_path: str) -> tuple[int, int, int]:
    """(Anzahl Eintraege, verschiedene Karten, Karten gesamt)."""
    with _conn(db_path) as conn:
        row = conn.execute(
            """SELECT COUNT(*) AS entries,
                      COUNT(DISTINCT card_id) AS unique_cards,
                      COALESCE(SUM(quantity), 0) AS total
               FROM collection"""
        ).fetchone()
        return row["entries"], row["unique_cards"], row["total"]


def collection_untranslated_count(db_path: str) -> int:
    """Anzahl verschiedener Karten im Bestand ohne deutsche Uebersetzung
    (name_de IS NULL). Zaehlt Karten, nicht Bestandseintraege/Drucke."""
    with _conn(db_path) as conn:
        row = conn.execute(
            """SELECT COUNT(DISTINCT col.card_id) AS n
               FROM collection col JOIN cards c ON c.id = col.card_id
               WHERE c.name_de IS NULL"""
        ).fetchone()
        return int(row["n"])


def collection_summary_stats(
    db_path: str,
) -> tuple[int, int, int, int]:
    """(Eintraege, verschiedene Karten, Karten gesamt, ohne DE-Uebersetzung).
    Fuehrt collection_stats + collection_untranslated_count in einem DB-Trip zusammen."""
    with _conn(db_path) as conn:
        row = conn.execute(
            """SELECT COUNT(*) AS entries,
                      COUNT(DISTINCT col.card_id) AS unique_cards,
                      COALESCE(SUM(col.quantity), 0) AS total,
                      COUNT(DISTINCT CASE WHEN c.name_de IS NULL
                                         THEN col.card_id END) AS untranslated
               FROM collection col
               JOIN cards c ON c.id = col.card_id"""
        ).fetchone()
        return (
            row["entries"], row["unique_cards"],
            row["total"], row["untranslated"],
        )


def collection_overview(db_path: str) -> list[sqlite3.Row]:
    """Bestand mit Kartennamen und Gesamtmenge je Karte."""
    with _conn(db_path) as conn:
        return conn.execute(
            """SELECT c.id, COALESCE(c.name_de, c.name) AS name, c.type,
                      SUM(col.quantity) AS total
               FROM collection col
               JOIN cards c ON c.id = col.card_id
               GROUP BY c.id
               ORDER BY sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name)"""
        ).fetchall()


def collection_set_overview(db_path: str) -> list[dict]:
    """Sammlung je Set: fuer jedes Set (Kuerzel vor dem '-', z. B. RA01), in
    dem mindestens eine eigene Karte vorkommt: 'total' verschiedene Karten
    im Set (Kartendaten), 'owned' davon in der Sammlung (beliebiger Druck),
    'owned_print' davon mit einem eigenen Druck genau dieses Sets (Abgleich
    ueber das Kuerzel, so passen DE- und EN-Codes) und 'pct' = owned/total.
    Dazu je Set 'rarity_total' (Paare Karte + Seltenheit laut Kartendaten)
    und 'rarity_owned' (davon mit eigenem Druck dieses Sets in genau der
    Seltenheit). Sortiert nach Anteil absteigend, dann Set-Name."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            """WITH cs AS (
                   SELECT UPPER(substr(set_code, 1, instr(set_code, '-') - 1))
                              AS prefix, card_id, set_name,
                          NULLIF(rarity, '') AS rarity
                   FROM card_sets WHERE instr(set_code, '-') > 1),
               owned AS (SELECT DISTINCT card_id FROM collection),
               prints AS (
                   SELECT DISTINCT card_id,
                          UPPER(substr(set_code, 1, instr(set_code, '-') - 1))
                              AS prefix
                   FROM collection WHERE instr(set_code, '-') > 1),
               own_rar AS (
                   SELECT DISTINCT card_id,
                          UPPER(substr(set_code, 1, instr(set_code, '-') - 1))
                              AS prefix, rarity
                   FROM collection
                   WHERE instr(set_code, '-') > 1 AND COALESCE(rarity, '') != '')
               SELECT cs.prefix, MIN(cs.set_name) AS name,
                      COUNT(DISTINCT cs.card_id) AS total,
                      COUNT(DISTINCT o.card_id) AS owned,
                      COUNT(DISTINCT p.card_id) AS owned_print,
                      COUNT(DISTINCT cs.card_id || '|' || cs.rarity) AS rarity_total,
                      COUNT(DISTINCT CASE WHEN r.card_id IS NOT NULL
                                     THEN cs.card_id || '|' || cs.rarity END)
                          AS rarity_owned
               FROM cs
               LEFT JOIN owned o ON o.card_id = cs.card_id
               LEFT JOIN prints p ON p.card_id = cs.card_id
                                 AND p.prefix = cs.prefix
               LEFT JOIN own_rar r ON r.card_id = cs.card_id
                                  AND r.prefix = cs.prefix
                                  AND r.rarity = cs.rarity
               GROUP BY cs.prefix
               HAVING COUNT(DISTINCT o.card_id) > 0"""
        ).fetchall()
    out = [{"prefix": r["prefix"], "name": html.unescape(r["name"] or ""),
            "total": r["total"], "owned": r["owned"],
            "owned_print": r["owned_print"],
            "rarity_total": r["rarity_total"], "rarity_owned": r["rarity_owned"],
            "pct": r["owned"] / r["total"] if r["total"] else 0.0}
           for r in rows]
    # Bei gleichem Anteil die groesseren Sets zuerst (sonst fuehren
    # Dutzende 1/1-Promo-Sets die Liste an).
    out.sort(key=lambda s: (-s["pct"], -s["total"], s["name"].casefold(), s["prefix"]))
    return out


def set_missing_cards(db_path: str, prefix: str) -> list[dict]:
    """Karten eines Sets (Kuerzel vor dem '-', z. B. RA01), die in der
    Sammlung fehlen -- kein Druck irgendeines Sets vorhanden. Je Karte:
    'card_id', 'name' (deutsch, sonst englisch), 'name_en', 'codes' (Set-
    Nummern in diesem Set, englisch wie in den Kartendaten), 'rarities'.
    Sortiert nach Set-Nummer, dann Name."""
    prefix = (prefix or "").strip().rstrip("-").upper()
    if not prefix:
        return []
    with _conn(db_path) as conn:
        rows = conn.execute(
            """SELECT cs.card_id, cs.set_code, cs.rarity,
                      COALESCE(c.name_de, c.name) AS name, c.name AS name_en
               FROM card_sets cs JOIN cards c ON c.id = cs.card_id
               WHERE UPPER(cs.set_code) LIKE ?
                 AND cs.card_id NOT IN (SELECT card_id FROM collection)""",
            (prefix + "-%",),
        ).fetchall()
    cards: dict[int, dict] = {}
    for r in rows:
        card = cards.setdefault(r["card_id"], {
            "card_id": r["card_id"], "name": r["name"], "name_en": r["name_en"],
            "codes": [], "rarities": []})
        if r["set_code"] and r["set_code"] not in card["codes"]:
            card["codes"].append(r["set_code"])
        if r["rarity"] and r["rarity"] not in card["rarities"]:
            card["rarities"].append(r["rarity"])
    out = list(cards.values())
    for c in out:
        c["codes"].sort()
        c["rarities"].sort(key=str.casefold)
    out.sort(key=lambda c: (c["codes"][0] if c["codes"] else "",
                            name_sort_key(c["name"]), c["name"]))
    return out


def set_missing_rarities(db_path: str, prefix: str) -> list[dict]:
    """Seltenheiten eines Sets (Kuerzel wie RA01), die dir als Druck dieses
    Sets fehlen: je Paar Karte + Seltenheit aus den Kartendaten, zu dem es
    keinen eigenen Druck mit diesem Kuerzel und genau dieser Seltenheit gibt
    (Drucke ohne erfasste Seltenheit zaehlen nicht). Je Eintrag 'card_id',
    'name', 'name_en', 'rarity', 'codes' (Set-Nummern, englisch), 'owned'
    (Kopien der Karte insgesamt, beliebiger Druck) und 'have' (eigene
    Seltenheiten dieser Karte im Set). Sortiert nach Set-Nummer, Name,
    Seltenheit."""
    prefix = (prefix or "").strip().rstrip("-").upper()
    if not prefix:
        return []
    with _conn(db_path) as conn:
        rows = conn.execute(
            f"""SELECT cs.card_id, cs.set_code, cs.rarity,
                       COALESCE(c.name_de, c.name) AS name, c.name AS name_en,
                       {owned_sql("cs.card_id")} AS owned
                FROM card_sets cs JOIN cards c ON c.id = cs.card_id
                WHERE UPPER(cs.set_code) LIKE ? AND COALESCE(cs.rarity, '') != ''""",
            (prefix + "-%",),
        ).fetchall()
        have_rows = conn.execute(
            """SELECT DISTINCT card_id, rarity FROM collection
               WHERE UPPER(set_code) LIKE ? AND COALESCE(rarity, '') != ''""",
            (prefix + "-%",),
        ).fetchall()
    have: dict[int, set[str]] = {}
    for r in have_rows:
        have.setdefault(r["card_id"], set()).add(r["rarity"])
    owned_keys = {(cid, x.casefold()) for cid, xs in have.items() for x in xs}
    items: dict[tuple[int, str], dict] = {}
    for r in rows:
        key = (r["card_id"], r["rarity"].casefold())
        if key in owned_keys:
            continue
        item = items.setdefault(key, {
            "card_id": r["card_id"], "name": r["name"], "name_en": r["name_en"],
            "rarity": r["rarity"], "codes": [], "owned": r["owned"],
            "have": sorted(have.get(r["card_id"], ()), key=str.casefold)})
        if r["set_code"] and r["set_code"] not in item["codes"]:
            item["codes"].append(r["set_code"])
    out = list(items.values())
    for i in out:
        i["codes"].sort()
    out.sort(key=lambda i: (i["codes"][0] if i["codes"] else "",
                            name_sort_key(i["name"]), i["name"],
                            i["rarity"].casefold()))
    return out
