"""Datenzugriff der GUI: kapselt alle SQL-Abfragen, die die UI braucht.

Einzige Stelle der GUI mit eigenem SQL (Whitelist gegen Spalten aus
Benutzereingaben); alles andere laeuft ueber die yugioh_db-Fassade.
"""

from __future__ import annotations

import os

import yugioh_db as ydb
from yugioh_db import is_set_code  # noqa: F401 (auch fuer Aufrufer)


# ---------------------------------------------------------------------------
# Datenzugriff -- kapselt alle SQL-Abfragen, die die UI braucht
# ---------------------------------------------------------------------------

# Suchfilter nach dem Aufbau der Karte. Innerhalb einer Gruppe gilt ODER
# (Synchro oder Xyz), zwischen den Gruppen UND (Synchro und FINSTERNIS).
KIND_SQL = {
    "monster": "c.type LIKE '%Monster%'",
    "spell": "c.type = 'Spell Card'",
    "trap": "c.type = 'Trap Card'",
}
# Monsterart = Rahmen der Karte ('effect' ist der orange Rahmen, nicht
# "hat einen Effekt" -- Fusions-/Synchro-/... Monster haben eigene Rahmen).
FRAME_SQL = {
    "normal": "c.frame_type IN ('normal', 'normal_pendulum')",
    "effect": "c.frame_type IN ('effect', 'effect_pendulum')",
    "ritual": "c.frame_type LIKE 'ritual%'",
    "fusion": "c.frame_type LIKE 'fusion%'",
    "synchro": "c.frame_type LIKE 'synchro%'",
    "xyz": "c.frame_type LIKE 'xyz%'",
    "pendulum": "c.frame_type LIKE '%pendulum'",
    "link": "c.frame_type = 'link'",
}
# Merkmale aus der Typzeile (Empfaenger, Flipp, ...).
TRAIT_SQL = {
    "tuner": "c.type LIKE '%Tuner%'",
    "flip": "c.type LIKE '%Flip%'",
    "gemini": "c.type LIKE '%Gemini%'",
    "spirit": "c.type LIKE '%Spirit%'",
    "union": "c.type LIKE '%Union%'",
    "toon": "c.type LIKE '%Toon%'",
}
_OWNED_SQL = (f"{ydb.owned_sql('c.id')} AS owned, "
              "(SELECT w.quantity FROM wishlist w WHERE w.card_id = c.id) AS wish, "
              "(SELECT b.status FROM card_banlist b WHERE b.card_id = c.id "
              f"AND b.format = '{ydb.BANLIST_FORMAT}') AS ban")

# Banlisten-Filter der Suche (banlist): Status der TCG-Liste oder 'any'.
_BAN_EXISTS = ("EXISTS (SELECT 1 FROM card_banlist b WHERE b.card_id = c.id "
               f"AND b.format = '{ydb.BANLIST_FORMAT}'")
BANLIST_SQL = {"any": _BAN_EXISTS + ")"}
BANLIST_SQL.update({status: f"{_BAN_EXISTS} AND b.status = '{status}')"
                    for status in ydb.BAN_STATUS_ORDER})

# Besitz-Filter der Suche (ownership): Schluessel -> SQL-Bedingung.
# 'free' = frei verfuegbar wie in der Sammlung und der Ueberschussliste:
# Bestand > max(eigene Decks, Wunsch) -- Regel in der Sicht free_cards.
OWNERSHIP_SQL = {
    "owned": "EXISTS (SELECT 1 FROM collection col WHERE col.card_id = c.id)",
    "not_owned": "NOT EXISTS (SELECT 1 FROM collection col WHERE col.card_id = c.id)",
    "free": ydb.free_sql("c.id"),
    "wish": "EXISTS (SELECT 1 FROM wishlist w WHERE w.card_id = c.id)",
}


def _in_group(sql_map: dict[str, str], keys) -> str | None:
    """ODER-Verknuepfung der gewaehlten Schluessel einer Filtergruppe."""
    parts = [sql_map[k] for k in keys or () if k in sql_map]
    return "(" + " OR ".join(parts) + ")" if parts else None


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _name_rank_order(text: str) -> tuple[str, list]:
    """ORDER BY fuer die Textsuche: Treffer im Kartennamen (de oder en) vor
    Treffern nur im Kartentext -- gestuft nach exakt, Name beginnt mit dem
    Wort, Wort irgendwo im Namen, Name beginnt mit dem Text, Name enthaelt
    ihn; innerhalb einer Stufe die Volltext-Relevanz. ("Ash" findet so
    "Ash Blossom & Joyous Spring" vor "Priestess of the Ashened City".)"""
    folded = text.casefold()
    t = _escape_like(folded)
    tiers = (("=", folded, False), ("LIKE", t + " %", False),
             ("LIKE", "% " + t + " %", True), ("LIKE", t + "%", False),
             ("LIKE", "%" + t + "%", False))
    parts, params = [], []
    for rank, (op, pattern, padded) in enumerate(tiers):
        esc = " ESCAPE '\\'" if op == "LIKE" else ""
        cols = [f"' ' || casefold({col}) || ' '" if padded else f"casefold({col})"
                for col in ("c.name", "c.name_de")]
        parts.append(f"WHEN {cols[0]} {op} ?{esc} OR {cols[1]} {op} ?{esc} "
                     f"THEN {rank}")
        params += [pattern, pattern]
    sql = (" ORDER BY CASE " + " ".join(parts) + f" ELSE {len(tiers)} END, "
           "cards_fts.rank, sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name) LIMIT ?")
    return sql, params


class CardRepository:
    # Whitelist, damit Spaltennamen nie aus Benutzereingaben kommen.
    _FILTER_COLUMNS = ("type", "attribute", "archetype", "race")

    def __init__(self, db_path: str = ydb.DEFAULT_DB):
        self.db_path = db_path

    def exists(self) -> bool:
        return os.path.exists(self.db_path)

    def distinct(self, column: str) -> list[str]:
        if column not in self._FILTER_COLUMNS:
            raise ValueError(f"Unzulässige Spalte: {column}")
        conn = ydb._connect(self.db_path)
        try:
            rows = conn.execute(
                f"SELECT DISTINCT {column} FROM cards "
                f"WHERE {column} IS NOT NULL AND {column} != '' "
                f"ORDER BY {column}"
            ).fetchall()
            return [r[0] for r in rows]
        finally:
            conn.close()

    def query(
        self,
        *,
        text: str = "",
        kind: str | None = None,
        frames=(),
        attributes=(),
        race: str | None = None,
        traits=(),
        level_min: int | None = None,
        level_max: int | None = None,
        link_min: int | None = None,
        link_max: int | None = None,
        scale_min: int | None = None,
        scale_max: int | None = None,
        atk_min: int | None = None,
        atk_max: int | None = None,
        def_min: int | None = None,
        def_max: int | None = None,
        st_kinds=(),
        archetype: str | None = None,
        wording: str | None = None,
        only_collection: bool = False,
        ownership: str | None = None,
        banlist: str | None = None,
        limit: int = 300,
    ) -> list:
        """Kartensuche nach dem Aufbau der Karte. Text: Name/Kartentext
        (FTS), zusaetzlich die Kartennummer (Passcode, nur Ziffern) oder
        eine Set-Nummer (RA01-DE008: deutsche Codes werden auf die
        englischen der Kartendaten abgebildet, eigene Drucke zaehlen mit).
        Gruppen (frames, attributes, traits, st_kinds) verknuepfen ODER,
        alle Filter untereinander UND; None/leer = egal. 'wording' setzt
        ensure_wording_flags voraus. 'ownership' (OWNERSHIP_SQL: owned,
        not_owned, free, wish) filtert nach Besitz; only_collection ist der
        alte Kurzweg fuer 'owned'. 'banlist' (BANLIST_SQL: Forbidden,
        Limited, Semi-Limited oder any) filtert nach der TCG-Banliste. Jede
        Zeile traegt 'owned' (Bestand), 'wish' (Ziel-Menge auf der
        Wunschliste oder None) und 'ban' (TCG-Status oder None)."""
        clauses: list[str] = []
        params: list = []
        order_params: list = []       # Parameter im ORDER BY (nach den Filtern)
        text = (text or "").strip()
        order = " ORDER BY sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name) LIMIT ?"
        base_select = f"SELECT c.*, {_OWNED_SQL} FROM cards c"
        if text and is_set_code(text):
            # Set-Nummer: kein Volltext (der zerlegte die Nummer in Woerter).
            base = (base_select + " WHERE (c.id IN (SELECT card_id FROM card_sets "
                    "WHERE set_code = ?) OR c.id IN (SELECT card_id FROM collection "
                    "WHERE casefold(set_code) = ?))")
            params += [ydb.localize_set_code(text.upper(), "EN"), text.casefold()]
        elif text:
            # Benutzereingabe als Phrase + Praefix; Anfuehrungszeichen escapen,
            # damit kein FTS-Syntaxfehler entsteht.
            safe = text.replace('"', '""')
            if text.isdigit():
                # Ziffern: Kartennummer ODER Name/Text ("7" ist auch ein Name).
                base = (base_select + " WHERE (c.id IN (SELECT rowid FROM cards_fts "
                        "WHERE cards_fts MATCH ?) OR c.id = ?)")
                params += [f'"{safe}"*', int(text)]
                order = (" ORDER BY (c.id = ?) DESC, "
                         "sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name) LIMIT ?")
                order_params.append(int(text))
            else:
                base = (f"SELECT c.*, {_OWNED_SQL} FROM cards_fts "
                        "JOIN cards c ON c.id = cards_fts.rowid "
                        "WHERE cards_fts MATCH ?")
                params.append(f'"{safe}"*')
                order, order_params = _name_rank_order(text)
        else:
            base = base_select + " WHERE 1=1"

        if kind in KIND_SQL:
            clauses.append(KIND_SQL[kind])
        for group in (_in_group(FRAME_SQL, frames), _in_group(TRAIT_SQL, traits)):
            if group:
                clauses.append(group)
        if attributes:
            clauses.append(f"c.attribute IN ({','.join('?' * len(attributes))})")
            params += list(attributes)
        if st_kinds:
            clauses.append(f"c.race IN ({','.join('?' * len(st_kinds))})")
            params += list(st_kinds)
        if race:
            clauses.append("c.race = ?"); params.append(race)
        if archetype:
            clauses.append("c.archetype = ?"); params.append(archetype)
        for column, lo, hi in (("c.level", level_min, level_max),
                               ("c.link_value", link_min, link_max),
                               ("c.scale", scale_min, scale_max),
                               ("c.atk", atk_min, atk_max),
                               ("c.def", def_min, def_max)):
            if lo is not None:
                clauses.append(f"{column} >= ?"); params.append(lo)
            if hi is not None:
                clauses.append(f"{column} <= ?"); params.append(hi)
        if level_min is not None or level_max is not None:
            clauses.append("c.frame_type != 'link'")      # Link hat keine Stufe
        if wording:
            clauses.append("c.wording_flags LIKE ?"); params.append(f"%,{wording},%")
        if only_collection and not ownership:
            ownership = "owned"
        if ownership in OWNERSHIP_SQL:
            clauses.append(OWNERSHIP_SQL[ownership])
        if banlist in BANLIST_SQL:
            clauses.append(BANLIST_SQL[banlist])

        params += order_params
        sql = base + "".join(" AND " + c for c in clauses) + order
        params.append(limit)

        conn = ydb._connect(self.db_path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def monster_races(self) -> list[str]:
        """Typen (Drache, Hexer, ...) der Monster -- ohne die Zauber-/
        Fallen-Arten, die die API ebenfalls in 'race' ablegt."""
        conn = ydb._connect(self.db_path)
        try:
            return [r[0] for r in conn.execute(
                "SELECT DISTINCT race FROM cards WHERE type LIKE '%Monster%' "
                "AND race IS NOT NULL AND race != '' ORDER BY race")]
        finally:
            conn.close()

    def set_count(self, card_id: int) -> int:
        """In wie vielen Sets (verschiedene Set-Nummern) die Karte erschien."""
        conn = ydb._connect(self.db_path)
        try:
            return conn.execute(
                "SELECT COUNT(DISTINCT set_code) FROM card_sets WHERE card_id = ?",
                (card_id,)).fetchone()[0]
        finally:
            conn.close()

    def card_count(self) -> int:
        """Anzahl Karten in den Kartendaten (Statusleiste)."""
        if not self.exists():
            return 0
        conn = ydb._connect(self.db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        finally:
            conn.close()

    def owned_count(self, card_id: int) -> int:
        conn = ydb._connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT COALESCE(SUM(quantity), 0) AS n "
                "FROM collection WHERE card_id = ?",
                (card_id,),
            ).fetchone()
            return int(row["n"]) if row else 0
        finally:
            conn.close()

    def get_card(self, card_id: int):
        conn = ydb._connect(self.db_path)
        try:
            return conn.execute(
                "SELECT * FROM cards WHERE id = ?", (card_id,)
            ).fetchone()
        finally:
            conn.close()
