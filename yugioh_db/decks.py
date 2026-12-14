"""Decks: CRUD, Zonen, Bestands-Abgleich, Regeln, .ydk-Import/-Export.

Die 3-Kopien-Regel wird hier erzwungen (ueber alle Zonen zusammen);
Referenz-Decks (kind='reference', Meta-Korpus) binden keinen Bestand.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Optional

from .cards import (
    PLAY_INFO_COLUMNS, card_category, deck_zone_for, play_info_from_row,
)
from .banlist import banlist_check_text, banlist_date, deck_banlist_issues
from .schema import _conn, bound_sql, name_sort_key, owned_sql


# ---------------------------------------------------------------------------
# Deckbuilding
# ---------------------------------------------------------------------------

MAIN_MIN, MAIN_MAX = 40, 60
EXTRA_MAX = SIDE_MAX = 15
MAX_COPIES = 3


def create_deck(
    db_path: str, name: str, kind: Optional[str] = None,
    source: Optional[str] = None, format_date: Optional[str] = None,
) -> int:
    """kind='reference' legt ein Referenz-Deck (Korpus) an; Standard ist
    ein eigenes Deck (kind NULL)."""
    with _conn(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO decks (name, kind, source, format_date) "
            "VALUES (?,?,?,?)",
            (name, kind, source, format_date),
        )
        conn.commit()
        return cur.lastrowid


def list_decks(db_path: str) -> list[sqlite3.Row]:
    """Nur eigene Decks -- Referenz-Decks (Korpus) bleiben bewusst draussen,
    damit Deck-Auswahl, Heimat-Deck und Filter sie nie anbieten."""
    with _conn(db_path) as conn:
        return conn.execute(
            "SELECT deck_id, name FROM decks WHERE kind IS NULL ORDER BY name"
        ).fetchall()


def list_reference_decks(db_path: str) -> list[sqlite3.Row]:
    """Der Korpus: importierte Meta-Listen mit Quelle, Stand und Kartenzahl,
    neueste zuerst (Listen ohne Datum zuletzt)."""
    with _conn(db_path) as conn:
        return conn.execute(
            """SELECT d.deck_id, d.name, d.source, d.format_date,
                      COALESCE((SELECT SUM(dc.quantity) FROM deck_cards dc
                                WHERE dc.deck_id = d.deck_id), 0) AS cards
               FROM decks d WHERE d.kind = 'reference'
               ORDER BY d.format_date IS NULL, d.format_date DESC, d.name"""
        ).fetchall()


def delete_deck(db_path: str, deck_id: int) -> None:
    with _conn(db_path) as conn:
        conn.execute("DELETE FROM decks WHERE deck_id = ?", (deck_id,))
        conn.commit()


def rename_deck(db_path: str, deck_id: int, name: str) -> None:
    with _conn(db_path) as conn:
        conn.execute("UPDATE decks SET name = ? WHERE deck_id = ?", (name, deck_id))
        conn.commit()


def duplicate_deck(db_path: str, deck_id: int, name: str) -> int:
    """Tiefe Kopie eines Decks: Karten aller Zonen, Notizen, Art/Quelle und
    Side-Plaene. Kombos behalten ihr Heimat-Deck (die Kopie ist ein neues
    Deck, keine zweite Heimat). Rueckgabe: deck_id der Kopie."""
    with _conn(db_path) as conn:
        src = conn.execute(
            "SELECT kind, source, format_date, notes FROM decks WHERE deck_id = ?",
            (deck_id,),
        ).fetchone()
        if src is None:
            raise ValueError(f"Deck {deck_id} nicht gefunden.")
        new_id = conn.execute(
            "INSERT INTO decks (name, kind, source, format_date, notes) "
            "VALUES (?,?,?,?,?)",
            (name, src["kind"], src["source"], src["format_date"], src["notes"]),
        ).lastrowid
        conn.execute(
            "INSERT INTO deck_cards (deck_id, card_id, zone, quantity) "
            "SELECT ?, card_id, zone, quantity FROM deck_cards WHERE deck_id = ?",
            (new_id, deck_id),
        )
        for plan in conn.execute(
            "SELECT plan_id, name, notes FROM side_plans WHERE deck_id = ? "
            "ORDER BY plan_id", (deck_id,)
        ).fetchall():
            plan_id = conn.execute(
                "INSERT INTO side_plans (deck_id, name, notes) VALUES (?,?,?)",
                (new_id, plan["name"], plan["notes"]),
            ).lastrowid
            conn.execute(
                "INSERT INTO side_plan_cards (plan_id, card_id, direction, quantity) "
                "SELECT ?, card_id, direction, quantity FROM side_plan_cards "
                "WHERE plan_id = ?",
                (plan_id, plan["plan_id"]),
            )
        conn.commit()
        return new_id


def deck_notes(db_path: str, deck_id: int) -> str:
    with _conn(db_path) as conn:
        row = conn.execute(
            "SELECT notes FROM decks WHERE deck_id = ?", (deck_id,)
        ).fetchone()
        return (row["notes"] or "") if row else ""


def set_deck_notes(db_path: str, deck_id: int, notes: str) -> None:
    with _conn(db_path) as conn:
        conn.execute(
            "UPDATE decks SET notes = ? WHERE deck_id = ?",
            (notes.strip() or None, deck_id),
        )
        conn.commit()


def deck_cards(db_path: str, deck_id: int, zone: str) -> list[sqlite3.Row]:
    with _conn(db_path) as conn:
        return conn.execute(
            """SELECT dc.card_id, COALESCE(c.name_de, c.name) AS name,
                      c.type, c.frame_type, dc.quantity
               FROM deck_cards dc
               JOIN cards c ON c.id = dc.card_id
               WHERE dc.deck_id = ? AND dc.zone = ?
               ORDER BY sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name)""",
            (deck_id, zone),
        ).fetchall()


def _total_copies(conn: sqlite3.Connection, deck_id: int, card_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) AS n FROM deck_cards "
        "WHERE deck_id = ? AND card_id = ?",
        (deck_id, card_id),
    ).fetchone()
    return int(row["n"])


def add_card_to_deck(
    db_path: str, deck_id: int, card_id: int,
    zone: Optional[str] = None, count: int = 1,
) -> tuple[int, str]:
    """Fuegt Kopien hinzu. zone=None -> automatische Zuordnung (main/extra).
    Beachtet die 3-Kopien-Regel und die Zonen-Logik.
    Rueckgabe: (tatsaechlich hinzugefuegt, Hinweistext)."""
    with _conn(db_path) as conn:
        card = conn.execute(
            "SELECT type, frame_type FROM cards WHERE id = ?", (card_id,)
        ).fetchone()
        if card is None:
            return (0, "Karte nicht gefunden.")
        natural = deck_zone_for(card["frame_type"], card["type"])
        if zone is None:
            zone = natural
        if zone not in ("main", "extra", "side"):
            return (0, "Unbekannte Zone.")
        if zone != "side" and zone != natural:
            target = "Extra Deck" if natural == "extra" else "Main Deck"
            return (0, f"Diese Karte gehört ins {target}.")

        allowed = max(0, MAX_COPIES - _total_copies(conn, deck_id, card_id))
        add = min(count, allowed)
        if add <= 0:
            return (0, f"Maximal {MAX_COPIES} Kopien je Karte erreicht.")

        existing = conn.execute(
            "SELECT quantity FROM deck_cards "
            "WHERE deck_id = ? AND card_id = ? AND zone = ?",
            (deck_id, card_id, zone),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE deck_cards SET quantity = quantity + ? "
                "WHERE deck_id = ? AND card_id = ? AND zone = ?",
                (add, deck_id, card_id, zone),
            )
        else:
            conn.execute(
                "INSERT INTO deck_cards (deck_id, card_id, zone, quantity) "
                "VALUES (?,?,?,?)",
                (deck_id, card_id, zone, add),
            )
        conn.commit()
        msg = "" if add == count else f"Nur {add} hinzugefügt ({MAX_COPIES}-Kopien-Grenze)."
        return (add, msg)


def change_deck_quantity(
    db_path: str, deck_id: int, card_id: int, zone: str, delta: int
) -> None:
    """Erhoeht/senkt die Menge in einer Zone. Auf 0 -> Eintrag entfernt.
    Erhoehung beachtet die 3-Kopien-Regel ueber alle Zonen."""
    with _conn(db_path) as conn:
        if delta > 0:
            allowed = MAX_COPIES - _total_copies(conn, deck_id, card_id)
            if allowed <= 0:
                return
            delta = min(delta, allowed)
        row = conn.execute(
            "SELECT quantity FROM deck_cards "
            "WHERE deck_id = ? AND card_id = ? AND zone = ?",
            (deck_id, card_id, zone),
        ).fetchone()
        if row is None:
            return
        new = row["quantity"] + delta
        if new <= 0:
            conn.execute(
                "DELETE FROM deck_cards "
                "WHERE deck_id = ? AND card_id = ? AND zone = ?",
                (deck_id, card_id, zone),
            )
        else:
            conn.execute(
                "UPDATE deck_cards SET quantity = ? "
                "WHERE deck_id = ? AND card_id = ? AND zone = ?",
                (new, deck_id, card_id, zone),
            )
        conn.commit()


def remove_deck_card(db_path: str, deck_id: int, card_id: int, zone: str) -> None:
    with _conn(db_path) as conn:
        conn.execute(
            "DELETE FROM deck_cards "
            "WHERE deck_id = ? AND card_id = ? AND zone = ?",
            (deck_id, card_id, zone),
        )
        conn.commit()


def move_deck_card(
    db_path: str, deck_id: int, card_id: int,
    from_zone: str, to_zone: str, count: int = 1,
) -> tuple[int, str]:
    """Verschiebt Kopien zwischen Zonen (z.B. Main<->Side). Prueft die Zonen-Logik.
    Die Gesamtzahl bleibt gleich, die 3-Kopien-Regel ist daher nicht betroffen."""
    with _conn(db_path) as conn:
        card = conn.execute(
            "SELECT type, frame_type FROM cards WHERE id = ?", (card_id,)
        ).fetchone()
        if card is None:
            return (0, "Karte nicht gefunden.")
        natural = deck_zone_for(card["frame_type"], card["type"])
        if to_zone != "side" and to_zone != natural:
            return (0, "Zielzone passt nicht zum Kartentyp.")
        src = conn.execute(
            "SELECT quantity FROM deck_cards "
            "WHERE deck_id = ? AND card_id = ? AND zone = ?",
            (deck_id, card_id, from_zone),
        ).fetchone()
        if src is None:
            return (0, "")
        move = min(count, src["quantity"])
        if src["quantity"] - move <= 0:
            conn.execute(
                "DELETE FROM deck_cards "
                "WHERE deck_id = ? AND card_id = ? AND zone = ?",
                (deck_id, card_id, from_zone),
            )
        else:
            conn.execute(
                "UPDATE deck_cards SET quantity = quantity - ? "
                "WHERE deck_id = ? AND card_id = ? AND zone = ?",
                (move, deck_id, card_id, from_zone),
            )
        dst = conn.execute(
            "SELECT quantity FROM deck_cards "
            "WHERE deck_id = ? AND card_id = ? AND zone = ?",
            (deck_id, card_id, to_zone),
        ).fetchone()
        if dst:
            conn.execute(
                "UPDATE deck_cards SET quantity = quantity + ? "
                "WHERE deck_id = ? AND card_id = ? AND zone = ?",
                (move, deck_id, card_id, to_zone),
            )
        else:
            conn.execute(
                "INSERT INTO deck_cards (deck_id, card_id, zone, quantity) "
                "VALUES (?,?,?,?)",
                (deck_id, card_id, to_zone, move),
            )
        conn.commit()
        return (move, "")


def deck_availability(db_path: str, deck_id: int) -> list[dict]:
    """Sammlung<->Deck-Abgleich fuer ein Deck. Karten liegen physisch vor:
    Kopien, die in anderen Decks stecken, stehen diesem Deck nicht zur
    Verfuegung. Je Karte im Deck (alle Zonen):
      in_deck   -- Kopien in diesem Deck
      owned     -- Kopien im Bestand (alle Drucke zusammen)
      elsewhere -- Kopien, die andere Decks binden
      missing   -- fuer dieses Deck fehlende Kopien
    Nur Hinweis-Charakter: das Deckbuilding wird nicht blockiert (geplante
    Kaeufe / Proxies bleiben moeglich)."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            f"""SELECT dc.card_id, c.name, c.name_de,
                      SUM(dc.quantity) AS in_deck,
                      {owned_sql("dc.card_id")} AS owned,
                      COALESCE((SELECT SUM(o.quantity) FROM own_deck_cards o
                                WHERE o.card_id = dc.card_id
                                  AND o.deck_id != dc.deck_id), 0) AS elsewhere
               FROM deck_cards dc JOIN cards c ON c.id = dc.card_id
               WHERE dc.deck_id = ?
               GROUP BY dc.card_id
               ORDER BY sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name)""",
            (deck_id,),
        ).fetchall()
    out = []
    for r in rows:
        available = max(0, r["owned"] - r["elsewhere"])
        out.append({
            "card_id": r["card_id"],
            "name": r["name_de"] or r["name"],
            "in_deck": r["in_deck"],
            "owned": r["owned"],
            "elsewhere": r["elsewhere"],
            "missing": max(0, r["in_deck"] - available),
        })
    return out


def shopping_list(db_path: str, include_wishlist: bool = True) -> list[dict]:
    """Einkaufsliste ueber alle EIGENEN Decks (Referenz-Decks zaehlen nicht),
    alle Zonen: benoetigt wird die Summe der Kopien -- alle Decks sollen
    gleichzeitig aufgebaut sein koennen (Kopien in anderen Decks binden
    Bestand). Mit include_wishlist zaehlt auch die Wunschliste: Bedarf =
    max(Summe der Decks, Wunsch-Menge). Je Karte mit Fehlmenge:
      needed  -- benoetigte Kopien (Decks bzw. Wunsch)
      owned   -- Kopien im Bestand (alle Drucke zusammen)
      missing -- needed - owned (nur Karten mit missing > 0)
      decks   -- [(Deckname, Kopien), ...]
      wish    -- Wunsch-Menge (0 = nicht auf der Wunschliste)"""
    with _conn(db_path) as conn:
        rows = conn.execute(
            f"""SELECT od.card_id, COALESCE(c.name_de, c.name) AS name,
                      od.deck_name AS deck, SUM(od.quantity) AS copies,
                      {owned_sql("od.card_id")} AS owned
               FROM own_deck_cards od
               JOIN cards c ON c.id = od.card_id
               GROUP BY od.card_id, od.deck_id
               ORDER BY sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name), od.deck_name""",
        ).fetchall()
    cards: dict[int, dict] = {}
    for r in rows:
        entry = cards.setdefault(r["card_id"], {
            "card_id": r["card_id"], "name": r["name"], "needed": 0,
            "owned": r["owned"], "decks": [],
        })
        entry["needed"] += r["copies"]
        entry["decks"].append((r["deck"], r["copies"]))
    for entry in cards.values():
        entry["wish"] = 0
    if include_wishlist:
        with _conn(db_path) as conn:
            wishes = conn.execute(
                f"""SELECT w.card_id, w.quantity, COALESCE(c.name_de, c.name) AS name,
                          {owned_sql("w.card_id")} AS owned
                   FROM wishlist w JOIN cards c ON c.id = w.card_id""").fetchall()
        for w in wishes:
            entry = cards.setdefault(w["card_id"], {
                "card_id": w["card_id"], "name": w["name"], "needed": 0,
                "owned": w["owned"], "decks": [],
            })
            entry["wish"] = w["quantity"]
            entry["needed"] = max(entry["needed"], w["quantity"])
    out = []
    for entry in cards.values():
        entry["missing"] = max(0, entry["needed"] - entry["owned"])
        if entry["missing"]:
            out.append(entry)
    out.sort(key=lambda e: (name_sort_key(e["name"]), e["name"]))
    return out


def deck_shopping_list(db_path: str, deck_id: int) -> list[dict]:
    """Einkaufsliste fuer EIN eigenes Deck -- dieselben Fehlmengen wie
    „⚠ fehlt n“ im Deck-Tab (deck_availability: Kopien in anderen eigenen
    Decks binden Bestand). Felder wie shopping_list; 'needed' = Kopien in
    diesem Deck, 'missing' = fuer dieses Deck fehlend, 'decks'/'wish' aus
    der Gesamtliste (wofuer die Karte sonst noch gebraucht wird)."""
    overall = {e["card_id"]: e for e in shopping_list(db_path)}
    out = []
    for a in deck_availability(db_path, deck_id):
        if not a["missing"]:
            continue
        other = overall.get(a["card_id"], {})
        out.append({
            "card_id": a["card_id"], "name": a["name"], "needed": a["in_deck"],
            "owned": a["owned"], "missing": a["missing"],
            "decks": other.get("decks", []), "wish": other.get("wish", 0),
        })
    return out


def card_bound_in_decks(db_path: str, card_id: int) -> int:
    """Wie viele Kopien einer Karte ueber alle EIGENEN Decks zusammen
    verplant sind (Referenz-Decks binden keinen physischen Bestand)."""
    with _conn(db_path) as conn:
        row = conn.execute(f"SELECT {bound_sql('?')} AS n", (card_id,)).fetchone()
        return int(row["n"])


def deck_counts(db_path: str, deck_id: int) -> dict:
    """Kartenzahl je Zone als {'main': n, 'extra': n, 'side': n}."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            "SELECT zone, COALESCE(SUM(quantity), 0) AS n FROM deck_cards "
            "WHERE deck_id = ? GROUP BY zone",
            (deck_id,),
        ).fetchall()
        counts = {"main": 0, "extra": 0, "side": 0}
        for r in rows:
            counts[r["zone"]] = int(r["n"])
        return counts


def _ranked(counter: dict) -> list[tuple]:
    """[(schluessel, n)] absteigend nach n, bei Gleichstand nach Schluessel."""
    return sorted(counter.items(), key=lambda kv: (-kv[1], str(kv[0])))


def deck_composition(db_path: str, deck_id: int, zones=("main",)) -> dict:
    """Zusammensetzung eines Decks (Kopien gewichtet) fuer die Statistik.

    Rueckgabe: {'total', 'categories': {monster, spell, trap, other},
    'levels': [(stufe, n)] aufsteigend (nur Main-Deck-Monster -- Rang/Link
    der Extra-Deck-Monster sind keine Stufe), 'extra_kinds': [(frame, n)]
    (fusion/synchro/xyz/link), 'attributes', 'races', 'spell_kinds',
    'trap_kinds', 'archetypes': [(name, n)] nach Haeufigkeit,
    'no_archetype': n, 'avg_atk': float|None (Monster mit bekanntem ATK;
    '?' = -1 zaehlt nicht), 'atk_unknown': Kopien mit ATK '?'}.
    Werte bleiben englisch (API); die Anzeige uebersetzt."""
    zones = tuple(zones)
    marks = ",".join("?" * len(zones))
    with _conn(db_path) as conn:
        rows = conn.execute(
            f"""SELECT c.type, c.frame_type, c.level, c.race, c.attribute,
                       c.archetype, c.atk, SUM(dc.quantity) AS n
                FROM deck_cards dc JOIN cards c ON c.id = dc.card_id
                WHERE dc.deck_id = ? AND dc.zone IN ({marks})
                GROUP BY dc.card_id""",
            (deck_id, *zones),
        ).fetchall()
    cats = {"monster": 0, "spell": 0, "trap": 0, "other": 0}
    levels: dict = {}
    extra_kinds: dict = {}
    attributes: dict = {}
    races: dict = {}
    spell_kinds: dict = {}
    trap_kinds: dict = {}
    archetypes: dict = {}
    no_archetype = atk_sum = atk_n = atk_unknown = 0

    def bump(d: dict, key, n: int) -> None:
        if key is not None and key != "":
            d[key] = d.get(key, 0) + n

    for r in rows:
        n = int(r["n"])
        cat = card_category(r["type"])
        cats[cat] += n
        if r["archetype"]:
            bump(archetypes, r["archetype"], n)
        else:
            no_archetype += n
        if cat == "spell":
            bump(spell_kinds, r["race"], n)
        elif cat == "trap":
            bump(trap_kinds, r["race"], n)
        elif cat == "monster":
            bump(attributes, r["attribute"], n)
            bump(races, r["race"], n)
            if deck_zone_for(r["frame_type"], r["type"] or "") == "extra":
                frame = (r["frame_type"] or "").replace("_pendulum", "")
                bump(extra_kinds, frame or "other", n)
            elif r["level"] is not None:
                bump(levels, int(r["level"]), n)
            if r["atk"] is not None and r["atk"] >= 0:
                atk_sum += r["atk"] * n
                atk_n += n
            elif r["atk"] is not None:
                atk_unknown += n
    return {
        "total": sum(cats.values()),
        "categories": cats,
        "levels": sorted(levels.items()),
        "extra_kinds": _ranked(extra_kinds),
        "attributes": _ranked(attributes),
        "races": _ranked(races),
        "spell_kinds": _ranked(spell_kinds),
        "trap_kinds": _ranked(trap_kinds),
        "archetypes": _ranked(archetypes),
        "no_archetype": no_archetype,
        "avg_atk": atk_sum / atk_n if atk_n else None,
        "atk_unknown": atk_unknown,
    }


def validate_deck(db_path: str, deck_id: int) -> list[tuple[bool, str]]:
    """Prueft die offiziellen Grundregeln. Rueckgabe: Liste von (ok, Text)."""
    counts = deck_counts(db_path, deck_id)
    m, e, s = counts["main"], counts["extra"], counts["side"]
    checks = [
        (MAIN_MIN <= m <= MAIN_MAX, f"Main {m} ({MAIN_MIN}-{MAIN_MAX})"),
        (e <= EXTRA_MAX, f"Extra {e} (max. {EXTRA_MAX})"),
        (s <= SIDE_MAX, f"Side {s} (max. {SIDE_MAX})"),
    ]
    with _conn(db_path) as conn:
        over = conn.execute(
            """SELECT COALESCE(c.name_de, c.name) AS name, SUM(dc.quantity) AS n
               FROM deck_cards dc JOIN cards c ON c.id = dc.card_id
               WHERE dc.deck_id = ?
               GROUP BY dc.card_id HAVING n > ?""",
            (deck_id, MAX_COPIES),
        ).fetchall()
    for r in over:
        checks.append((False, f"{r['name']}: {r['n']} Kopien"))
    # TCG-Banliste: beratend wie alles hier (nur ohne geladene Liste still).
    if banlist_date(db_path) is not None:
        issues = deck_banlist_issues(db_path, deck_id)
        checks.extend((False, banlist_check_text(i)) for i in issues)
        if not issues:
            checks.append((True, "Banliste (TCG)"))
    return checks


# ---------------------------------------------------------------------------
# Side-Plaene (je Matchup: Side-Karten rein, Main/Extra-Karten raus)
# ---------------------------------------------------------------------------
# Beratend wie die Bestandswarnung: side_plan_check meldet Unstimmigkeiten
# (auch nachtraeglich, wenn das Deck sich aendert), blockiert aber nichts.

def list_side_plans(db_path: str, deck_id: int) -> list[dict]:
    """Side-Plaene eines Decks mit Summen: [{'plan_id', 'name', 'notes',
    'n_in', 'n_out'}], nach Name."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            """SELECT p.plan_id, p.name, p.notes,
                      COALESCE((SELECT SUM(quantity) FROM side_plan_cards
                                WHERE plan_id = p.plan_id AND direction = 'in'), 0) AS n_in,
                      COALESCE((SELECT SUM(quantity) FROM side_plan_cards
                                WHERE plan_id = p.plan_id AND direction = 'out'), 0) AS n_out
               FROM side_plans p WHERE p.deck_id = ?
               ORDER BY p.name COLLATE NOCASE, p.plan_id""",
            (deck_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def create_side_plan(db_path: str, deck_id: int, name: str,
                     notes: Optional[str] = None) -> int:
    with _conn(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO side_plans (deck_id, name, notes) VALUES (?,?,?)",
            (deck_id, name, (notes or "").strip() or None),
        )
        conn.commit()
        return cur.lastrowid


def update_side_plan(db_path: str, plan_id: int, name: str,
                     notes: Optional[str] = None) -> None:
    with _conn(db_path) as conn:
        conn.execute(
            "UPDATE side_plans SET name = ?, notes = ? WHERE plan_id = ?",
            (name, (notes or "").strip() or None, plan_id),
        )
        conn.commit()


def delete_side_plan(db_path: str, plan_id: int) -> None:
    with _conn(db_path) as conn:
        conn.execute("DELETE FROM side_plans WHERE plan_id = ?", (plan_id,))
        conn.commit()


def get_side_plan(db_path: str, plan_id: int) -> Optional[sqlite3.Row]:
    with _conn(db_path) as conn:
        return conn.execute(
            "SELECT plan_id, deck_id, name, notes FROM side_plans WHERE plan_id = ?",
            (plan_id,),
        ).fetchone()


def side_plan_cards(db_path: str, plan_id: int) -> dict[str, dict[int, int]]:
    """{'in': {card_id: n}, 'out': {card_id: n}}."""
    out: dict[str, dict[int, int]] = {"in": {}, "out": {}}
    with _conn(db_path) as conn:
        for r in conn.execute(
            "SELECT card_id, direction, quantity FROM side_plan_cards "
            "WHERE plan_id = ?", (plan_id,)
        ):
            out[r["direction"]][r["card_id"]] = int(r["quantity"])
    return out


def set_side_plan_cards(db_path: str, plan_id: int,
                        ins: dict[int, int], outs: dict[int, int]) -> None:
    """Ersetzt die Karten eines Plans; Mengen <= 0 entfallen."""
    with _conn(db_path) as conn:
        conn.execute("DELETE FROM side_plan_cards WHERE plan_id = ?", (plan_id,))
        for direction, cards in (("in", ins), ("out", outs)):
            for cid, n in cards.items():
                if n > 0:
                    conn.execute(
                        "INSERT INTO side_plan_cards (plan_id, card_id, direction, "
                        "quantity) VALUES (?,?,?,?)",
                        (plan_id, cid, direction, int(n)),
                    )
        conn.commit()


def _side_zones(conn: sqlite3.Connection, deck_id: int,
                ins: dict[int, int], outs: dict[int, int]):
    """Wendet Side-Karten auf ein Deck an (nur gerechnet, nichts
    geschrieben). Rueckgabe (zonen, hinweise): zonen = {'main'|'extra':
    {card_id: kopien}} nach dem Siden; 'raus' nimmt hoechstens vorhandene
    Kopien (erst Main, dann Extra), 'rein' hoechstens Side-Kopien (Zone nach
    Kartentyp)."""
    zones: dict[str, dict[int, int]] = {"main": {}, "extra": {}, "side": {}}
    for r in conn.execute(
        "SELECT card_id, zone, quantity FROM deck_cards WHERE deck_id = ?",
        (deck_id,),
    ):
        zones[r["zone"]][r["card_id"]] = int(r["quantity"])
    ids = sorted(set(ins) | set(outs))
    cards = {}
    if ids:
        marks = ",".join("?" * len(ids))
        cards = {
            r["id"]: r for r in conn.execute(
                f"SELECT id, COALESCE(name_de, name) AS name, type, frame_type "
                f"FROM cards WHERE id IN ({marks})", ids)
        }

    def name(cid: int) -> str:
        return cards[cid]["name"] if cid in cards else str(cid)

    notes: list[str] = []
    for cid in sorted(outs, key=lambda c: (name_sort_key(name(c)), name(c))):
        want = int(outs[cid])
        if want <= 0:
            continue
        left = want
        for zone in ("main", "extra"):
            take = min(left, zones[zone].get(cid, 0))
            if take:
                zones[zone][cid] -= take
                left -= take
        if left:
            notes.append(f"Raus: {name(cid)} — {left}× mehr als in Main/Extra")
    for cid in sorted(ins, key=lambda c: (name_sort_key(name(c)), name(c))):
        want = int(ins[cid])
        if want <= 0:
            continue
        take = min(want, zones["side"].get(cid, 0))
        if take < want:
            notes.append(f"Rein: {name(cid)} — {want - take}× mehr als im Side Deck")
        if take and cid in cards:
            zone = deck_zone_for(cards[cid]["frame_type"], cards[cid]["type"])
            zones[zone][cid] = zones[zone].get(cid, 0) + take
    n_in = sum(n for n in ins.values() if n > 0)
    n_out = sum(n for n in outs.values() if n > 0)
    if n_in != n_out:
        notes.append(f"Rein {n_in} ≠ Raus {n_out}")
    result = {z: {c: n for c, n in zones[z].items() if n > 0}
              for z in ("main", "extra")}
    main = sum(result["main"].values())
    if not MAIN_MIN <= main <= MAIN_MAX:
        notes.append(f"Main nach dem Siden: {main} ({MAIN_MIN}-{MAIN_MAX})")
    extra = sum(result["extra"].values())
    if extra > EXTRA_MAX:
        notes.append(f"Extra nach dem Siden: {extra} (max. {EXTRA_MAX})")
    return result, notes


def _apply_side_plan(conn: sqlite3.Connection, plan_id: int):
    """_side_zones fuer einen gespeicherten Plan."""
    plan = conn.execute(
        "SELECT deck_id FROM side_plans WHERE plan_id = ?", (plan_id,)
    ).fetchone()
    if plan is None:
        raise ValueError(f"Side-Plan {plan_id} nicht gefunden.")
    cards: dict[str, dict[int, int]] = {"in": {}, "out": {}}
    for r in conn.execute(
        "SELECT card_id, direction, quantity FROM side_plan_cards "
        "WHERE plan_id = ?", (plan_id,)
    ):
        cards[r["direction"]][r["card_id"]] = int(r["quantity"])
    return _side_zones(conn, plan["deck_id"], cards["in"], cards["out"])


def side_plan_check(db_path: str, plan_id: int) -> list[str]:
    """Hinweise zu einem Side-Plan (leer = stimmig). Beratend."""
    with _conn(db_path) as conn:
        return _apply_side_plan(conn, plan_id)[1]


def side_plan_preview(db_path: str, deck_id: int,
                      ins: dict[int, int], outs: dict[int, int]) -> list[str]:
    """Hinweise fuer noch nicht gespeicherte Side-Karten (Dialog-Vorschau)."""
    with _conn(db_path) as conn:
        return _side_zones(conn, deck_id, ins, outs)[1]


# ---------------------------------------------------------------------------
# Deck-Import/-Export (.ydk)
# ---------------------------------------------------------------------------
# .ydk ist das YGOPro-Format: je Zeile ein Passcode, Abschnitte "#main",
# "#extra" und "!side"; weitere "#..."-Zeilen sind Kommentare. Die Passcodes
# sind identisch mit unseren Karten-IDs, daher braucht es kein Mapping.

def export_deck_ydk(db_path: str, deck_id: int) -> str:
    """Serialisiert ein Deck als .ydk-Text (je Kopie eine Zeile)."""
    with _conn(db_path) as conn:
        deck = conn.execute(
            "SELECT name FROM decks WHERE deck_id = ?", (deck_id,)
        ).fetchone()
        if deck is None:
            raise ValueError(f"Deck {deck_id} nicht gefunden.")
        lines = [f"#created by YugiohSammlung - {deck['name']}"]
        for zone, header in (("main", "#main"), ("extra", "#extra"), ("side", "!side")):
            lines.append(header)
            rows = conn.execute(
                """SELECT dc.card_id, dc.quantity
                   FROM deck_cards dc JOIN cards c ON c.id = dc.card_id
                   WHERE dc.deck_id = ? AND dc.zone = ?
                   ORDER BY sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name)""",
                (deck_id, zone),
            ).fetchall()
            for r in rows:
                lines.extend([str(r["card_id"])] * r["quantity"])
        return "\n".join(lines) + "\n"


def parse_ydk(
    text: str, unreadable: Optional[list[str]] = None
) -> dict[str, list[int]]:
    """Zerlegt .ydk-Text in {'main': [ids...], 'extra': [...], 'side': [...]}.
    Jede Kopie steht einzeln in der Liste. Kommentare werden ignoriert;
    sonstige nicht lesbare Zeilen landen (falls uebergeben) in 'unreadable'.
    Ein UTF-8-BOM am Dateianfang wird entfernt."""
    zones: dict[str, list[int]] = {"main": [], "extra": [], "side": []}
    current = "main"
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if not line:
            continue
        lower = line.lower()
        if lower in ("#main", "#extra"):
            current = lower[1:]
        elif lower == "!side":
            current = "side"
        elif line.startswith(("#", "!")):
            continue  # Kommentar (z.B. "#created by ...")
        elif line.isascii() and line.isdigit():  # '²'/'０' sind isdigit()
            zones[current].append(int(line))
        elif unreadable is not None:
            unreadable.append(line)
    return zones


def import_deck_ydk(
    db_path: str, name: str, text: str, kind: Optional[str] = None,
    source: Optional[str] = None, format_date: Optional[str] = None,
) -> tuple[Optional[int], dict]:
    """Legt aus .ydk-Text ein neues Deck an. Erzwingt die 3-Kopien-Regel und
    korrigiert Main/Extra anhand des Kartentyps (Side bleibt Side).
    kind='reference' (plus source/format_date) importiert in den Korpus
    statt in die eigenen Decks.

    Rueckgabe: (deck_id, report). deck_id ist None, wenn keine einzige Karte
    importiert werden konnte (dann wird auch kein Deck angelegt). report:
      imported  -- importierte Kopien je Zone {'main': n, ...}
      unknown   -- Passcodes ohne Karte in der DB (DB veraltet/fremde Karte)
      capped    -- Kartennamen, bei denen Kopien ueber der 3er-Grenze wegfielen
      moved     -- Kartennamen, die in die zum Typ passende Zone wandern mussten
      unreadable -- Zeilen, die weder Passcode noch Abschnitt/Kommentar sind
    Kartennamen im Report sind deutsch (Englisch als Fallback).
    """
    unreadable: list[str] = []
    zones = parse_ydk(text, unreadable)
    report = _empty_import_report()
    report["unreadable"] = unreadable
    with _conn(db_path) as conn:
        deck_id = _import_zones(conn, name, zones, report, kind, source,
                                format_date)
        return (deck_id, report)


def _empty_import_report() -> dict:
    return {
        "imported": {"main": 0, "extra": 0, "side": 0},
        "unknown": [], "capped": [], "moved": [], "unreadable": [],
    }


def _import_zones(
    conn: sqlite3.Connection, name: str, zones: dict[str, list[int]],
    report: dict, kind: Optional[str] = None, source: Optional[str] = None,
    format_date: Optional[str] = None,
) -> Optional[int]:
    """Gemeinsamer Kern von .ydk- und Listen-Import: legt aus
    {zone: [card_id je Kopie]} ein Deck an (3-Kopien-Grenze, Main/Extra nach
    Kartentyp korrigiert) und fuellt 'report'. None = keine Karte, kein Deck."""
    # Kopien je (zone, card_id) zaehlen; Zone ggf. korrigieren.
    counts: dict[tuple[str, int], int] = {}
    cards: dict[int, sqlite3.Row] = {}
    for zone, ids in zones.items():
        for cid in ids:
            if cid not in cards:
                row = conn.execute(
                    "SELECT COALESCE(name_de, name) AS name, type, "
                    "frame_type FROM cards WHERE id = ?",
                    (cid,),
                ).fetchone()
                cards[cid] = row
            card = cards[cid]
            if card is None:
                if cid not in report["unknown"]:
                    report["unknown"].append(cid)
                continue
            target = zone
            if zone != "side":
                natural = deck_zone_for(card["frame_type"], card["type"])
                if natural != zone:
                    target = natural
                    if card["name"] not in report["moved"]:
                        report["moved"].append(card["name"])
            counts[(target, cid)] = counts.get((target, cid), 0) + 1

    # 3-Kopien-Grenze ueber alle Zonen zusammen durchsetzen.
    totals: dict[int, int] = {}
    for (zone, cid), n in sorted(counts.items()):
        have = totals.get(cid, 0)
        keep = min(n, max(0, MAX_COPIES - have))
        totals[cid] = have + keep
        if keep < n and cards[cid]["name"] not in report["capped"]:
            report["capped"].append(cards[cid]["name"])
        counts[(zone, cid)] = keep

    if not any(n > 0 for n in counts.values()):
        return None

    cur = conn.execute(
        "INSERT INTO decks (name, kind, source, format_date) "
        "VALUES (?,?,?,?)",
        (name, kind, source, format_date),
    )
    deck_id = cur.lastrowid
    for (zone, cid), n in counts.items():
        if n <= 0:
            continue
        conn.execute(
            "INSERT INTO deck_cards (deck_id, card_id, zone, quantity) "
            "VALUES (?,?,?,?)",
            (deck_id, cid, zone, n),
        )
        report["imported"][zone] += n
    conn.commit()
    return deck_id


# ---------------------------------------------------------------------------
# Deck-Import aus Decklisten (.txt/.md, Text aus .pdf)
# ---------------------------------------------------------------------------
# Liest die eigenen Deck-Exporte (.txt/.pdf/.md) und schlichte fremde Listen
# ("3x Name", "3 Name", "Name x3", Abschnitte Main/Extra/Side). Karten werden
# ueber den Namen (deutsch oder englisch, Gross/klein, Umlaute, Anfuehrungs-
# zeichen egal) oder den Passcode gefunden. Main/Extra korrigiert der Kern
# nach Kartentyp; ohne Abschnitte landet alles im Deck (Main/Extra auto).

_ZONE_WORDS = {
    "main": "main", "main deck": "main", "maindeck": "main", "deck": "main",
    "hauptdeck": "main", "monster": "main", "monsters": "main",
    "zauber": "main", "zauberkarten": "main", "spell": "main",
    "spells": "main", "falle": "main", "fallen": "main",
    "fallenkarten": "main", "trap": "main", "traps": "main",
    "extra": "extra", "extra deck": "extra", "extradeck": "extra",
    "side": "side", "side deck": "side", "sidedeck": "side",
}
# Ueberschriften, ab denen keine Deckliste mehr folgt (Exporte haengen dort
# Notizen, Side-Plaene, Rollen und Kombo-Bausteine an -- alle mit "2x Name").
_STOP_HEADINGS = (
    "notiz", "notes", "side-pl", "side pl", "konsistenz", "consistency",
    "kombo", "combo", "rollen", "roles",
)
_QTY_FIRST = re.compile(r"^(\d{1,2})\s*[x×]\s+(.+)$", re.IGNORECASE)
_QTY_LAST = re.compile(r"^(.+?)\s+[x×]\s*(\d{1,2})$", re.IGNORECASE)
_QTY_BARE = re.compile(r"^(\d{1,2})\s+(.+)$")
_MD_ESCAPE = re.compile(r"\\([\\`<>*_\[\]()#+.!-])")
_QUOTES = str.maketrans({
    "„": '"', "“": '"', "”": '"', "‟": '"', "«": '"', "»": '"',
    "‚": "'", "‘": "'", "’": "'", "`": "'", "´": "'",
    "–": "-", "—": "-", "‐": "-", "‑": "-", "\u00a0": " ",
})
# Marken aus der App (Banliste, Wunschliste), die mitkopiert sein koennen.
_NAME_MARKS = "★☆⛔①②"


def _list_name_key(name: str) -> str:
    """Abgleich-Schluessel fuer Kartennamen aus Listen (siehe name_sort_key,
    dazu einheitliche Anfuehrungszeichen/Striche und Leerraum)."""
    return " ".join(name_sort_key(name.translate(_QUOTES)).split())


def _heading(line: str) -> Optional[str]:
    """Titel einer markierten Ueberschrift ('## X', '== X ==', '**X**')
    oder None."""
    if line.startswith("#"):
        return line.lstrip("#").strip()
    if line.startswith("==") and line.rstrip("=").strip():
        return line.strip("=").strip()
    if len(line) > 4 and line.startswith("**") and line.endswith("**"):
        return line.strip("*").strip()
    return None


def _zone_of(title: str) -> Optional[str]:
    """Deck-Zone einer Ueberschrift ('Main Deck (40)', 'Extra:') oder None."""
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", title.casefold())
    t = re.sub(r"[\d:\-–—]+", " ", t)
    return _ZONE_WORDS.get(" ".join(t.split()))


def _strip_entry(line: str) -> str:
    """Aufzaehlungszeichen, Hervorhebung und Markdown-Escapes entfernen."""
    s = line.strip()
    s = re.sub(r"^(?:[-*•+]\s+|\d+[.)]\s+(?=\d))", "", s)
    s = s.replace("**", "").replace("__", "")
    return _MD_ESCAPE.sub(r"\1", s).strip()


def _parse_entry(line: str, strict: bool) -> Optional[tuple[int, str, bool]]:
    """(Anzahl, Name, explizit) einer Listenzeile oder None. strict (eigene
    Exporte) nimmt nur 'Nx Name' -- sonst saehen umbrochene Effekttexte
    ('2 Stufe-4-Monster') im PDF wie Eintraege aus."""
    m = _QTY_FIRST.match(line)
    if m:
        return (int(m.group(1)), m.group(2).strip(), True)
    if strict:
        return None
    m = _QTY_LAST.match(line)
    if m:
        return (int(m.group(2)), m.group(1).strip(), True)
    m = _QTY_BARE.match(line)
    if m:
        return (int(m.group(1)), m.group(2).strip(), False)
    return None


def parse_deck_list(text: str) -> dict[str, list[tuple[int, str, bool]]]:
    """Zerlegt eine Deckliste in {'main'|'extra'|'side': [(Anzahl, Name,
    explizit), ...]}. explizit = Menge mit 'x' notiert ('3x Name'/'Name x3');
    die blosse Form '3 Name' gilt nur, wenn der Name eine Karte trifft.
    Code-Bloecke, Effekt-/Typzeilen der Exporte und alles ab Notizen,
    Side-Plaenen, Konsistenz oder Kombo-Linien werden ignoriert."""
    lines = text.lstrip("\ufeff").splitlines()
    # Eigene Exporte (Typ-Zeile je Karte): nur 'Nx Name' gilt als Eintrag.
    strict = any(
        _strip_entry(ln).startswith("Typ: ") for ln in lines
    )
    zones: dict[str, list[tuple[int, str, bool]]] = {
        "main": [], "extra": [], "side": [],
    }
    current: Optional[str] = "main"
    stopped = False
    fence: Optional[str] = None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if fence is not None:
            if line.startswith(fence):
                fence = None
            continue
        if line.startswith(("```", "~~~")):
            fence = line[:3]
            continue
        title = _heading(line)
        if title is not None:
            entry = _parse_entry(_strip_entry(title), strict)
            if entry is None:
                zone = _zone_of(title)
                if zone is not None and not stopped:
                    current = zone
                elif title.casefold().startswith(_STOP_HEADINGS):
                    current = None
                    # In eigenen Exporten folgen danach nur noch Notizen und
                    # Kombo-Linien -- auch deren "## Main"-Zeilen zaehlen nicht.
                    stopped = strict
                continue
            line = title
        elif not strict:
            # Fremde Listen: auch unmarkierte Zeilen wie "Extra Deck:".
            zone = _zone_of(line.rstrip(":")) if len(line) < 40 else None
            if zone is not None and not _QTY_FIRST.match(line):
                current = zone
                continue
        if current is None:
            continue
        entry = _parse_entry(_strip_entry(line), strict)
        if entry is not None and entry[0] > 0:
            name = entry[1].strip(_NAME_MARKS + " ")
            if name:
                zones[current].append((entry[0], name, entry[2]))
    return zones


def deck_list_title(text: str) -> Optional[str]:
    """Deckname aus einer Liste ('Deck: X' bzw. '# Deck: X' der eigenen
    Exporte) oder None."""
    for raw in text.lstrip("\ufeff").splitlines()[:5]:
        line = raw.strip().lstrip("#").strip()
        if line.casefold().startswith("deck:"):
            return line[5:].strip() or None
    return None


def _card_name_index(conn: sqlite3.Connection) -> dict[str, int]:
    """Schluessel (_list_name_key) -> card_id ueber deutsche und englische
    Namen; bei Gleichstand gewinnt die kleinere ID."""
    index: dict[str, int] = {}
    for r in conn.execute(
        "SELECT id, name, name_de FROM cards ORDER BY id DESC"
    ):
        for n in (r["name_de"], r["name"]):
            if n:
                index[_list_name_key(n)] = r["id"]
    return index


def _resolve_list_name(
    index: dict[str, int], name: str, ids: set[int],
) -> Optional[int]:
    if name.isascii() and name.isdigit():
        return int(name) if int(name) in ids else None
    cid = index.get(_list_name_key(name))
    if cid is None:
        # Anhaengsel wie "(Limitiert)" oder "[Starter]" probeweise weglassen.
        short = re.sub(r"\s*(\([^()]*\)|\[[^\[\]]*\])\s*$", "", name)
        if short != name and short:
            cid = index.get(_list_name_key(short))
    return cid


def import_deck_list(
    db_path: str, name: str, text: str,
) -> tuple[Optional[int], dict]:
    """Legt aus einer Deckliste (.txt/.md, Text eines PDFs -- auch den
    eigenen Deck-Exporten) ein neues eigenes Deck an. Bericht wie
    import_deck_ydk; 'unknown' enthaelt hier nicht gefundene Kartennamen
    aus "3x Name"-Zeilen, 'unreadable' die aus blossen "3 Name"-Zeilen."""
    parsed = parse_deck_list(text)
    report = _empty_import_report()
    zones: dict[str, list[int]] = {"main": [], "extra": [], "side": []}
    with _conn(db_path) as conn:
        index = _card_name_index(conn)
        ids = set(index.values())
        for zone, entries in parsed.items():
            for qty, card_name, explicit in entries:
                cid = _resolve_list_name(index, card_name, ids)
                if cid is None and not explicit:
                    # "7 Colored Fish": die Ziffer gehoert zum Namen.
                    cid = _resolve_list_name(index, f"{qty} {card_name}", ids)
                    qty = 1
                if cid is None:
                    # "3x Name" ist sicher ein Eintrag; "3 Name" kann auch
                    # Fliesstext sein und landet bei den unlesbaren Zeilen.
                    bucket = report["unknown" if explicit else "unreadable"]
                    if card_name not in bucket:
                        bucket.append(card_name)
                    continue
                zones[zone].extend([cid] * qty)
        deck_id = _import_zones(conn, name, zones, report)
        return (deck_id, report)


def deck_play_lists(
    db_path: str, deck_id: int, side_plan_id: Optional[int] = None
) -> dict:
    """Karten fuer den Spielfeld-Test: Main- und Extra-Deck je als nach Kopien
    expandierte card_id-Liste (jede Kopie = ein ziehbares Exemplar) plus
    Anzeigenamen und Regel-Werten. Side bleibt aussen vor (es wird aus dem
    Main gezogen, das Extra ist sein eigener Stapel) -- ausser ein Side-Plan
    ist gewaehlt: dann gelten Main/Extra nach dem Siden (_apply_side_plan).
    Rueckgabe:
      {'main': [card_id, ...], 'extra': [card_id, ...], 'names': {id: name},
       'info': {id: play_info}}  (play_info siehe cards.play_info_from_row)."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            f"""SELECT dc.card_id, dc.zone, dc.quantity, {PLAY_INFO_COLUMNS}
               FROM deck_cards dc JOIN cards c ON c.id = dc.card_id
               WHERE dc.deck_id = ?
               ORDER BY dc.zone, sortkey(COALESCE(c.name_de, c.name)), COALESCE(c.name_de, c.name)""",
            (deck_id,),
        ).fetchall()
        if side_plan_id is not None:
            zones = _apply_side_plan(conn, side_plan_id)[0]
        else:
            zones = {"main": {}, "extra": {}}
            for r in rows:
                if r["zone"] in zones:
                    zones[r["zone"]][r["card_id"]] = int(r["quantity"])
    names: dict[int, str] = {}
    info: dict[int, dict] = {}
    for r in rows:
        names[r["card_id"]] = r["name"]
        info[r["card_id"]] = play_info_from_row(r)
    main: list[int] = []
    extra: list[int] = []
    for zone, target in (("main", main), ("extra", extra)):
        for cid, n in zones[zone].items():
            target.extend([cid] * n)
    return {"main": main, "extra": extra, "names": names, "info": info}


def _deck_zone_cards(conn: sqlite3.Connection, deck_id: int,
                     zones=("main", "extra")) -> dict[int, dict]:
    """{card_id: {'name', 'copies'}} fuer die Zonen eines Decks (Standard
    Main+Extra, Kopien je Karte zusammengezaehlt) -- Basis der Vergleiche."""
    zones = tuple(zones)
    marks = ",".join("?" * len(zones))
    rows = conn.execute(
        f"""SELECT dc.card_id, COALESCE(c.name_de, c.name) AS name,
                  SUM(dc.quantity) AS copies
           FROM deck_cards dc JOIN cards c ON c.id = dc.card_id
           WHERE dc.deck_id = ? AND dc.zone IN ({marks})
           GROUP BY dc.card_id""",
        (deck_id, *zones),
    ).fetchall()
    return {
        r["card_id"]: {"name": r["name"], "copies": int(r["copies"])}
        for r in rows
    }


def deck_corpus_diff(db_path: str, deck_id: int, ref_deck_id: int,
                     zones=("main", "extra")) -> dict:
    """Vergleicht ein Deck kopiengenau mit einem zweiten -- einer Referenz-/
    Korpus-Liste oder einem anderen eigenen Deck. Standard: Main+Extra
    zusammen (wie combo_coverage/corpus_edges; Side aussen vor); 'zones'
    waehlt andere Zonen (deck_compare vergleicht je Zone). Rueckgabe:
      {'ref_name', 'my_total', 'ref_total', 'ref_cards', 'shared_cards',
       'missing': [{card_id, name, mine, theirs, diff}],  # Referenz hat mehr
       'extra':   [{card_id, name, mine, theirs, diff}]}  # du hast mehr
    'missing'/'extra' nach Differenz absteigend, dann Name."""
    with _conn(db_path) as conn:
        ref = conn.execute(
            "SELECT name FROM decks WHERE deck_id = ?", (ref_deck_id,)
        ).fetchone()
        if ref is None:
            raise ValueError(f"Referenz-Deck {ref_deck_id} nicht gefunden.")
        mine = _deck_zone_cards(conn, deck_id, zones)
        theirs = _deck_zone_cards(conn, ref_deck_id, zones)
    missing, extra = [], []
    for cid in set(mine) | set(theirs):
        m = mine.get(cid, {}).get("copies", 0)
        t = theirs.get(cid, {}).get("copies", 0)
        name = (theirs.get(cid) or mine.get(cid))["name"]
        if t > m:
            missing.append({"card_id": cid, "name": name,
                            "mine": m, "theirs": t, "diff": t - m})
        elif m > t:
            extra.append({"card_id": cid, "name": name,
                          "mine": m, "theirs": t, "diff": m - t})
    missing.sort(key=lambda x: (-x["diff"], name_sort_key(x["name"]), x["name"]))
    extra.sort(key=lambda x: (-x["diff"], name_sort_key(x["name"]), x["name"]))
    return {
        "ref_name": ref["name"],
        "my_total": sum(c["copies"] for c in mine.values()),
        "ref_total": sum(c["copies"] for c in theirs.values()),
        "ref_cards": len(theirs),
        "shared_cards": len(set(mine) & set(theirs)),
        "missing": missing,
        "extra": extra,
    }


def deck_compare(db_path: str, deck_id: int, other_id: int) -> dict:
    """Zwei Decks je Zone vergleichen (fuer eigene Decks, z. B. ein Deck und
    seine Kopie): {'other_name', 'zones': {'main'|'extra'|'side':
    deck_corpus_diff-Ergebnis dieser Zone}, 'same': bool}. Eine Karte, die
    nur die Zone gewechselt hat, erscheint in beiden Zonen."""
    zones = {z: deck_corpus_diff(db_path, deck_id, other_id, zones=(z,))
             for z in ("main", "extra", "side")}
    return {
        "other_name": zones["main"]["ref_name"],
        "zones": zones,
        "same": not any(d["missing"] or d["extra"] for d in zones.values()),
    }
