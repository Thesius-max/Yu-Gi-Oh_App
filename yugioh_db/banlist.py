"""TCG-Banliste: Kartenstatus (verboten / limitiert / semi-limitiert) als
Referenzdaten und die Auswertung gegen eigene Decks.

Gespeichert in card_banlist (card_id, format, status) -- je Format eine
Liste, vorerst nur 'tcg'. Die Daten kommen von YGOPRODeck
(banlist_info.ban_tcg): mit jedem Kartendaten-Update (build_database) oder
einzeln ueber api.refresh_banlist. Wie die Bestandswarnung **beratend**:
validate_deck meldet Verstoesse, nichts wird blockiert (Referenz-Decks,
alte Listen, spaeter limitierte Karten). Importiert nur .schema.
"""

from __future__ import annotations

import datetime
from typing import Iterable, Optional

from .schema import _conn, name_sort_key

BANLIST_FORMAT = "tcg"
# API-Status -> erlaubte Kopien je Deck (Main + Extra + Side zusammen).
BAN_LIMITS = {"Forbidden": 0, "Limited": 1, "Semi-Limited": 2}
BAN_STATUS_ORDER = ("Forbidden", "Limited", "Semi-Limited")
BAN_STATUS_DE = {
    "Forbidden": "Verboten",
    "Limited": "Limitiert",
    "Semi-Limited": "Semi-limitiert",
}
# Kurzmarke fuer Listen (Deck-Zonen, Trefferliste).
BAN_MARK = {"Forbidden": "⛔", "Limited": "①", "Semi-Limited": "②"}
# Unter so vielen Eintraegen gilt eine API-Antwort als kaputt (die TCG-Liste
# hat seit Jahren deutlich ueber hundert Karten).
_MIN_BANLIST_ENTRIES = 30


def ban_limit(status: Optional[str]) -> int:
    """Erlaubte Kopien fuer einen Status (None = nicht auf der Liste = 3)."""
    return BAN_LIMITS.get(status or "", 3)


def ban_label(status: Optional[str]) -> str:
    """'Limitiert (1)' bzw. '' fuer Karten ohne Status."""
    if status not in BAN_LIMITS:
        return ""
    return f"{BAN_STATUS_DE[status]} ({BAN_LIMITS[status]})"


def banlist_from_cards(cards: Iterable[dict], fmt: str = BANLIST_FORMAT) -> dict[int, str]:
    """{card_id: Status} aus API-Kartendaten (banlist_info.ban_<fmt>);
    unbekannte Status werden ignoriert."""
    out: dict[int, str] = {}
    key = f"ban_{fmt}"
    for c in cards:
        status = (c.get("banlist_info") or {}).get(key)
        if status in BAN_LIMITS and c.get("id") is not None:
            out[int(c["id"])] = status
    return out


def check_banlist_plausible(banlist: dict[int, str]) -> None:
    """Leere/winzige Antwort -> RuntimeError (die alte Liste bleibt)."""
    if len(banlist) < _MIN_BANLIST_ENTRIES:
        raise RuntimeError(
            f"API lieferte nur {len(banlist)} Banlisten-Einträge -- "
            "Banliste nicht aktualisiert.")


def _store_banlist(conn, banlist: dict[int, str], fmt: str = BANLIST_FORMAT,
                   date: Optional[str] = None) -> dict[str, list]:
    """Liste eines Formats ersetzen (ohne commit, in der Transaktion des
    Aufrufers). Unbekannte Karten-IDs werden uebersprungen. Rueckgabe:
    Aenderungen {'added', 'changed', 'removed'} als Listen von
    (card_id, alt, neu)."""
    old = dict(conn.execute(
        "SELECT card_id, status FROM card_banlist WHERE format = ?", (fmt,)).fetchall())
    known = {r[0] for r in conn.execute(
        f"SELECT id FROM cards WHERE id IN ({','.join('?' * len(banlist))})",
        tuple(banlist)).fetchall()} if banlist else set()
    new = {cid: s for cid, s in banlist.items() if cid in known}
    conn.execute("DELETE FROM card_banlist WHERE format = ?", (fmt,))
    conn.executemany(
        "INSERT INTO card_banlist (card_id, format, status) VALUES (?,?,?)",
        [(cid, fmt, s) for cid, s in new.items()])
    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        (f"banlist_{fmt}_date", date or datetime.date.today().isoformat()))
    return {
        "added": [(c, None, s) for c, s in new.items() if c not in old],
        "changed": [(c, old[c], s) for c, s in new.items() if c in old and old[c] != s],
        "removed": [(c, s, None) for c, s in old.items() if c not in new],
    }


def banlist_date(db_path: str, fmt: str = BANLIST_FORMAT) -> Optional[str]:
    """Abrufdatum der gespeicherten Liste (ISO) oder None = nie geladen."""
    with _conn(db_path) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?",
                           (f"banlist_{fmt}_date",)).fetchone()
    return row[0] if row else None


def banlist_status(db_path: str, fmt: str = BANLIST_FORMAT) -> dict[int, str]:
    """{card_id: Status} der ganzen Liste -- ein Abruf je Neuaufbau (wie
    wishlist_card_ids), nie je Zeile."""
    with _conn(db_path) as conn:
        return dict(conn.execute(
            "SELECT card_id, status FROM card_banlist WHERE format = ?", (fmt,)).fetchall())


def card_ban_status(db_path: str, card_id: int, fmt: str = BANLIST_FORMAT) -> Optional[str]:
    with _conn(db_path) as conn:
        row = conn.execute(
            "SELECT status FROM card_banlist WHERE card_id = ? AND format = ?",
            (card_id, fmt)).fetchone()
    return row[0] if row else None


def deck_banlist_issues(db_path: str, deck_id: int,
                        fmt: str = BANLIST_FORMAT) -> list[dict]:
    """Karten eines Decks mit mehr Kopien als erlaubt (Main + Extra + Side
    zusammen, wie die 3er-Regel): {'card_id', 'name', 'status', 'limit',
    'copies'}; verbotene zuerst, dann nach Name."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            """SELECT dc.card_id, COALESCE(c.name_de, c.name) AS name,
                      b.status, SUM(dc.quantity) AS copies
               FROM deck_cards dc
               JOIN cards c ON c.id = dc.card_id
               JOIN card_banlist b ON b.card_id = dc.card_id AND b.format = ?
               WHERE dc.deck_id = ?
               GROUP BY dc.card_id""",
            (fmt, deck_id)).fetchall()
    out = [{"card_id": r["card_id"], "name": r["name"], "status": r["status"],
            "limit": ban_limit(r["status"]), "copies": r["copies"]}
           for r in rows if r["copies"] > ban_limit(r["status"])]
    out.sort(key=lambda i: (BAN_STATUS_ORDER.index(i["status"]),
                            name_sort_key(i["name"]), i["name"]))
    return out


def banlist_check_text(issue: dict) -> str:
    """Zeile fuer die Deck-Pruefung, z. B. 'Ash: 3 Kopien (Limitiert: 1)'."""
    if issue["limit"] == 0:
        return f"{issue['name']}: verboten (TCG)"
    return (f"{issue['name']}: {issue['copies']} Kopien "
            f"({BAN_STATUS_DE[issue['status']]}: {issue['limit']})")


def list_banlist(db_path: str, fmt: str = BANLIST_FORMAT) -> list[dict]:
    """Ganze Liste fuer die Uebersicht: je Karte 'card_id', 'name',
    'name_en', 'status', 'limit', 'owned' (Kopien im Bestand) und 'decks'
    [(eigenes Deck, Kopien)]. Sortiert nach Status, dann Name."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            """SELECT b.card_id, b.status, COALESCE(c.name_de, c.name) AS name,
                      c.name AS name_en,
                      (SELECT COALESCE(SUM(quantity), 0) FROM collection col
                       WHERE col.card_id = b.card_id) AS owned
               FROM card_banlist b JOIN cards c ON c.id = b.card_id
               WHERE b.format = ?""", (fmt,)).fetchall()
        decks = conn.execute(
            """SELECT od.card_id, od.deck_name, SUM(od.quantity) AS n
               FROM own_deck_cards od
               WHERE od.card_id IN (SELECT card_id FROM card_banlist WHERE format = ?)
               GROUP BY od.card_id, od.deck_id
               ORDER BY sortkey(od.deck_name), od.deck_name""", (fmt,)).fetchall()
    per_card: dict[int, list] = {}
    for d in decks:
        per_card.setdefault(d["card_id"], []).append((d["deck_name"], d["n"]))
    out = [{"card_id": r["card_id"], "name": r["name"], "name_en": r["name_en"],
            "status": r["status"], "limit": ban_limit(r["status"]),
            "owned": r["owned"], "decks": per_card.get(r["card_id"], [])}
           for r in rows]
    out.sort(key=lambda i: (BAN_STATUS_ORDER.index(i["status"]),
                            name_sort_key(i["name"]), i["name"]))
    return out
