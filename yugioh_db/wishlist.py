"""Wunschliste und Ueberschuss-/Tauschliste.

Wunschliste (Tabelle wishlist, Benutzerdaten): Karten, die du haben willst,
mit Ziel-Menge = so viele Kopien willst du *insgesamt* besitzen. Die
Einkaufsliste (decks.shopping_list) rechnet sie mit ein: Bedarf je Karte =
max(Summe der eigenen Decks, Wunsch-Menge).

Ueberschuss: Karten, von denen du mehr besitzt, als eigene Decks binden,
die Wunschliste verlangt und du immer behalten willst ('keep') -- das
Gegenstueck zur Einkaufsliste (Tausch-/Verkaufsliste).
"""

from __future__ import annotations

import datetime
from typing import Optional

from .collection import list_collection_cards, prints_summary
from .decks import deck_availability
from .schema import _conn, name_sort_key


def add_to_wishlist(db_path: str, card_id: int, quantity: int = 1,
                    notes: Optional[str] = None) -> int:
    """Karte auf die Wunschliste setzen. Steht sie schon drauf, wird die
    Ziel-Menge hoechstens erhoeht (nie gesenkt) und eine neue Notiz
    angehaengt. Rueckgabe: die gespeicherte Ziel-Menge."""
    quantity = max(1, int(quantity))
    notes = (notes or "").strip() or None
    with _conn(db_path) as conn:
        if conn.execute("SELECT 1 FROM cards WHERE id = ?", (card_id,)).fetchone() is None:
            raise ValueError(f"Karte {card_id} nicht gefunden.")
        row = conn.execute("SELECT quantity, notes FROM wishlist WHERE card_id = ?",
                           (card_id,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO wishlist (card_id, quantity, notes, added) VALUES (?,?,?,?)",
                (card_id, quantity, notes, datetime.date.today().isoformat()))
        else:
            merged = row["notes"]
            if notes and notes not in (merged or ""):
                merged = "; ".join(n for n in (merged, notes) if n)
            quantity = max(quantity, row["quantity"])
            conn.execute("UPDATE wishlist SET quantity = ?, notes = ? WHERE card_id = ?",
                         (quantity, merged, card_id))
        conn.commit()
    return quantity


def set_wishlist_quantity(db_path: str, card_id: int, quantity: int) -> None:
    """Ziel-Menge setzen; 0 oder weniger entfernt die Karte."""
    if quantity <= 0:
        remove_from_wishlist(db_path, card_id)
        return
    with _conn(db_path) as conn:
        conn.execute("UPDATE wishlist SET quantity = ? WHERE card_id = ?",
                     (int(quantity), card_id))
        conn.commit()


def set_wishlist_notes(db_path: str, card_id: int, notes: Optional[str]) -> None:
    with _conn(db_path) as conn:
        conn.execute("UPDATE wishlist SET notes = ? WHERE card_id = ?",
                     ((notes or "").strip() or None, card_id))
        conn.commit()


def remove_from_wishlist(db_path: str, card_id: int) -> None:
    with _conn(db_path) as conn:
        conn.execute("DELETE FROM wishlist WHERE card_id = ?", (card_id,))
        conn.commit()


def wishlist_quantity(db_path: str, card_id: int) -> int:
    """Ziel-Menge einer Karte (0 = nicht auf der Wunschliste)."""
    with _conn(db_path) as conn:
        row = conn.execute("SELECT quantity FROM wishlist WHERE card_id = ?",
                           (card_id,)).fetchone()
    return int(row["quantity"]) if row else 0


def list_wishlist(db_path: str, deck_id: Optional[int] = None,
                  without_deck: bool = False) -> list[dict]:
    """Wunschliste nach Name: je Karte 'card_id', 'name', 'name_en',
    'quantity' (Ziel), 'owned', 'missing' (= Ziel - Bestand, >= 0),
    'notes', 'added', 'decks' [(Deckname, Kopien)] und 'deck_ids' -- die
    eigenen Decks, in denen die Karte steckt (Referenz-Decks zaehlen nicht).
    deck_id: nur Wuensche fuer dieses Deck; without_deck: nur Wuensche, die
    in keinem eigenen Deck stecken."""
    with _conn(db_path) as conn:
        in_decks: dict[int, list] = {}
        for r in conn.execute(
                """SELECT dc.card_id, d.deck_id, d.name, SUM(dc.quantity) AS n
                   FROM deck_cards dc JOIN decks d ON d.deck_id = dc.deck_id
                   WHERE d.kind IS NULL
                     AND dc.card_id IN (SELECT card_id FROM wishlist)
                   GROUP BY dc.card_id, d.deck_id
                   ORDER BY sortkey(d.name), d.name"""):
            in_decks.setdefault(r["card_id"], []).append(
                (r["deck_id"], r["name"], int(r["n"])))
        rows = conn.execute(
            """SELECT w.card_id, w.quantity, w.notes, w.added,
                      COALESCE(c.name_de, c.name) AS name, c.name AS name_en,
                      COALESCE((SELECT SUM(col.quantity) FROM collection col
                                WHERE col.card_id = w.card_id), 0) AS owned
               FROM wishlist w JOIN cards c ON c.id = w.card_id
               ORDER BY sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name)"""
        ).fetchall()
    out = []
    for r in rows:
        decks = in_decks.get(r["card_id"], [])
        ids = [d for d, _n, _c in decks]
        if deck_id is not None and deck_id not in ids:
            continue
        if without_deck and decks:
            continue
        out.append({
            "card_id": r["card_id"], "name": r["name"], "name_en": r["name_en"],
            "quantity": r["quantity"], "owned": r["owned"],
            "missing": max(0, r["quantity"] - r["owned"]),
            "notes": r["notes"], "added": r["added"],
            "decks": [(name, n) for _d, name, n in decks], "deck_ids": ids,
        })
    return out


def wishlist_card_ids(db_path: str) -> dict[int, int]:
    """{card_id: Ziel-Menge} aller Wunschkarten -- fuer Markierungen (★)
    in Listen, ein Abruf je Neuaufbau."""
    with _conn(db_path) as conn:
        return {r["card_id"]: r["quantity"]
                for r in conn.execute("SELECT card_id, quantity FROM wishlist")}


def wish_deck_shortages(db_path: str, deck_id: int) -> list[dict]:
    """Fehlende Karten eines Decks auf die Wunschliste setzen. Ziel-Menge =
    Bestand + Fehlmenge (Kopien in anderen eigenen Decks binden Bestand,
    wie deck_availability); bestehende Wuensche werden nur angehoben.
    Rueckgabe: je geaenderter Karte {'card_id', 'name', 'quantity'}."""
    changed = []
    for a in deck_availability(db_path, deck_id):
        if not a["missing"]:
            continue
        target = a["owned"] + a["missing"]
        before = wishlist_quantity(db_path, a["card_id"])
        if add_to_wishlist(db_path, a["card_id"], target) != before:
            changed.append({"card_id": a["card_id"], "name": a["name"],
                            "quantity": target})
    return changed


def remove_fulfilled_wishes(db_path: str) -> int:
    """Erfuellte Wuensche (Bestand >= Ziel) entfernen. Rueckgabe: Anzahl."""
    done = [w["card_id"] for w in list_wishlist(db_path) if w["missing"] == 0]
    with _conn(db_path) as conn:
        conn.executemany("DELETE FROM wishlist WHERE card_id = ?", [(c,) for c in done])
        conn.commit()
    return len(done)


def collection_surplus(db_path: str, keep: int = 0) -> list[dict]:
    """Ueberschuss-/Tauschliste: Karten, von denen du mehr besitzt als
    gebraucht wird. Gebraucht = max(Kopien in allen eigenen Decks
    zusammen, Wunsch-Menge, keep). Referenz-Decks binden nichts. Je Karte:
    'card_id', 'name', 'owned', 'bound', 'wish', 'surplus', 'decks'
    [(Deckname, Kopien)], 'prints' (Drucke-Aufschluesselung des Bestands).
    Sortiert nach Ueberschuss absteigend, dann Name."""
    keep = max(0, int(keep))
    cards = list_collection_cards(db_path)
    with _conn(db_path) as conn:
        bound: dict[int, list] = {}
        for r in conn.execute(
                """SELECT dc.card_id, d.name, SUM(dc.quantity) AS n
                   FROM deck_cards dc JOIN decks d ON d.deck_id = dc.deck_id
                   WHERE d.kind IS NULL GROUP BY dc.card_id, dc.deck_id
                   ORDER BY d.name"""):
            bound.setdefault(r["card_id"], []).append((r["name"], int(r["n"])))
        wishes = {r["card_id"]: r["quantity"]
                  for r in conn.execute("SELECT card_id, quantity FROM wishlist")}
    out = []
    for c in cards:
        decks = bound.get(c["card_id"], [])
        in_decks = sum(n for _d, n in decks)
        wish = wishes.get(c["card_id"], 0)
        surplus = c["quantity"] - max(in_decks, wish, keep)
        if surplus > 0:
            out.append({"card_id": c["card_id"], "name": c["name"],
                        "owned": c["quantity"], "bound": in_decks, "wish": wish,
                        "surplus": surplus, "decks": decks,
                        "prints": prints_summary(c["prints"])})
    out.sort(key=lambda x: (-x["surplus"], name_sort_key(x["name"]), x["name"]))
    return out
