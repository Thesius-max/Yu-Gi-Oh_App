"""Text-/Markdown-/CSV-Exporte fuer Sammlung, Decks und Kombo-Linien.

Die Datenschicht erzeugt nur den fertigen Text; die GUI schreibt ihn als
.txt/.md (woertlich), .csv (mit BOM fuer Excel) oder .pdf (Monospace-Satz).
Grundsatz (Benutzer-Vorgabe 2026-10-06): Die **Sammlung** wird immer ohne
Effekttexte exportiert (Bestandsliste), ein **einzelnes Deck** immer mit
allem -- Typzeile, Effekttext, Kombo-Rolle, eigene Rulings und (ausser in
der CSV-Tabelle) Konsistenz und Kombo-Linien.
"""

from __future__ import annotations

import csv
import datetime
import io
import re
import sqlite3
from typing import Optional

from .analysis import deck_consistency
from .cards import (
    COLLECTION_CLASS_LABEL, COLLECTION_CLASS_ORDER, card_category, collection_class,
)
from .wishlist import collection_surplus, list_wishlist
from .collection import (
    COLLECTION_USAGE, collection_set_overview, list_collection_cards, prints_summary, set_missing_cards, set_missing_rarities,
)
from .combos import (
    COMBO_ROLES, ROLE_LABEL, combo_cards, combo_coverage, combo_steps,
    combo_variants, combos_for_deck, deck_role_summary, get_combo,
)
from .decks import (
    deck_cards, deck_notes, deck_shopping_list, list_side_plans, shopping_list,
    side_plan_cards,
    side_plan_check,
)
from .rulings import list_card_rulings
from .schema import _conn, name_sort_key


def export_deck_combos_text(db_path: str, deck_id: int) -> str:
    """Kombo-Linien eines Decks als lesbarer Text -- zum Weitergeben,
    z.B. wenn ein erfahrener Spieler ueber Deck und Linien schauen soll.
    Enthaelt Notation-Legende, Konsistenz, Rollen-Uebersicht und alle
    Kombos, die mindestens einen Baustein im Deck haben oder dieses Deck
    als Heimat-Deck fuehren (Reihenfolge wie im Deck-Tab: nach Abdeckung)."""
    with _conn(db_path) as conn:
        deck = conn.execute(
            "SELECT name FROM decks WHERE deck_id = ?", (deck_id,)
        ).fetchone()
    if deck is None:
        raise ValueError(f"Deck {deck_id} existiert nicht.")

    def pct(p: float) -> str:
        return f"{100 * p:.1f}".replace(".", ",") + " %"

    lines = [
        f"Kombo-Linien — {deck['name']}",
        f"Stand: {datetime.date.today().strftime('%d.%m.%Y')}",
        "",
        "Notation:  NS/SS = Normal/Special Summon · Act = Zauber/Falle"
        " aktivieren ·",
        "Eff1/Eff2 = (ersten/zweiten) Effekt aktivieren · Add = auf die"
        " Hand (Suche) ·",
        "GY = Friedhof · ED = Extra Deck · '->' verkettet Kosten/Wirkung/"
        "Resultat ·",
        "'| Lock: …' = Einschränkung · '[Req: …]' = Bedingung",
    ]

    stats = deck_consistency(db_path, deck_id)
    if stats["deck_size"] and stats["roles"].get("starter"):
        lines += ["", "== Konsistenz =="]
        lines.append("Kopien im Main: " + " · ".join(
            f"{ROLE_LABEL[r]} {stats['roles'][r]}"
            for r in COMBO_ROLES if stats["roles"].get(r)
        ))
        for hand, p in stats["hands"].items():
            ln = f"Starthand {hand}: ≥1 Starter {pct(p['starter'])}"
            if stats["roles"].get("handtrap"):
                ln += f" · ≥1 Handtrap {pct(p['handtrap'])}"
            lines.append(ln + f" · Brick {pct(p['brick'])}")

    summary = deck_role_summary(db_path, deck_id)
    if summary:
        lines += ["", "== Rollen im Deck (Main + Extra) =="]
        for role in COMBO_ROLES:
            cards = summary.get(role)
            if not cards:
                continue
            total = sum(c["copies"] for c in cards)
            lines.append(f"{ROLE_LABEL[role]} ({total}):")
            lines += [f"  {c['copies']}x {c['name']}" for c in cards]

    lines += ["", "== Kombo-Linien (nach Abdeckung im Deck) =="]
    count = 0
    for cb in combos_for_deck(db_path, deck_id):
        combo = get_combo(db_path, cb["combo_id"])
        if cb["present"] == 0 and combo["deck_id"] != deck_id:
            continue  # gehoert erkennbar nicht zu diesem Deck
        count += 1
        head = f"{count}) {combo['name']}"
        if combo["archetype"]:
            head += f"  [{combo['archetype']}]"
        lines += ["", head]
        info = []
        if combo["boss_name"]:
            info.append(f"Boss: {combo['boss_name']}")
        info.append(f"Abdeckung: {cb['covered']}/{cb['total']} Bausteine im Deck")
        lines.append("   " + " · ".join(info))
        if combo["notes"]:
            lines += [
                f"   {ln.strip()}"
                for ln in combo["notes"].splitlines() if ln.strip()
            ]
        cov = combo_coverage(db_path, cb["combo_id"], deck_id)
        roles = {
            p["card_id"]: p["role"] for p in combo_cards(db_path, cb["combo_id"])
        }
        if cov["pieces"]:
            lines.append("   Bausteine:")
        for p in cov["pieces"]:
            role = roles.get(p["card_id"])
            tag = f"  [{ROLE_LABEL[role]}]" if role else ""
            if p["missing"] == 0:
                gap = ""
            elif p["have"] == 0:
                gap = "  (fehlt im Deck)"
            else:
                gap = f"  (nur {p['have']}/{p['needed']} im Deck)"
            lines.append(f"     {p['needed']}x {p['name']}{tag}{gap}")
        steps = combo_steps(db_path, cb["combo_id"])
        if steps:
            lines.append("   Schritte:")
            lines += [f"     {s['step_no']}. {s['text']}" for s in steps]
        # Varianten (Interruption-Branches) unter der Hauptlinie auffuehren.
        for var in combo_variants(db_path, cb["combo_id"]):
            lines += ["", f"   ↳ Variante: {var['name']}"]
            vcombo = get_combo(db_path, var["combo_id"])
            if vcombo["notes"]:
                lines += [
                    f"     {ln.strip()}"
                    for ln in vcombo["notes"].splitlines() if ln.strip()
                ]
            vsteps = combo_steps(db_path, var["combo_id"])
            lines += [f"     {s['step_no']}. {s['text']}" for s in vsteps]
    if count == 0:
        lines.append("(Keine Kombos mit Bausteinen aus diesem Deck erfasst.)")
    return "\n".join(lines) + "\n"


# -- Sammlungs-/Deck-Export (Text, PDF-Quelle, KI-Markdown) -----------------
#
_EXPORT_CATEGORY_DE = {
    "monster": "Monster", "spell": "Zauber",
    "trap": "Falle", "other": "Sonstige",
}
_EXPORT_CATEGORY_ORDER = ("monster", "spell", "trap", "other")
# Filter-Notiz der Sammlung kennt zusaetzlich die Main-/Extra-Klassen.
_FILTER_CATEGORY_DE = {**_EXPORT_CATEGORY_DE, "monster": "Monster (alle)",
                       **COLLECTION_CLASS_LABEL}


def _export_filter_note(
    text: Optional[str], category: Optional[str],
    attribute: Optional[str], archetype: Optional[str],
    untranslated_only: bool = False, in_text: bool = False,
    usage: Optional[str] = None,
) -> str:
    """Kurzbeschreibung der aktiven Sammlungs-Filter (leer = keine)."""
    parts = []
    if text and text.strip():
        parts.append(f"Suche~„{text.strip()}“" + (" (+ Kartentext)" if in_text else ""))
    if category:
        parts.append("Klasse=" + _FILTER_CATEGORY_DE.get(category, category))
    if attribute:
        parts.append(f"Attribut={attribute}")
    if archetype:
        parts.append(f"Archetyp={archetype}")
    if untranslated_only:
        parts.append("nur unübersetzte")
    if usage:
        parts.append(dict(COLLECTION_USAGE).get(usage, usage))
    return " · ".join(parts)


def _card_details(db_path: str, card_ids: list[int]) -> dict[int, sqlite3.Row]:
    """Vollstaendige Anzeige-/Effektdaten je Karten-id (DE bevorzugt).
    Liefert ein Dict id -> Row; fehlende ids fehlen schlicht im Dict."""
    if not card_ids:
        return {}
    ph = ",".join("?" * len(card_ids))
    with _conn(db_path) as conn:
        rows = conn.execute(
            f"""SELECT id, COALESCE(name_de, name) AS name, name AS name_en,
                       type, frame_type, race, attribute, atk, def, level,
                       link_value, archetype,
                       COALESCE(desc_de, description) AS text
                FROM cards WHERE id IN ({ph})""",
            card_ids,
        ).fetchall()
    return {r["id"]: r for r in rows}


def _card_meta_line(d: sqlite3.Row) -> str:
    """Kompakte Typzeile fuer den KI-Export (Monster mit ATK/DEF, sonst Art)."""
    parts: list[str] = [d["type"] or "?"]
    if card_category(d["type"]) == "monster":
        if d["attribute"]:
            parts.append(d["attribute"])
        if d["race"]:
            parts.append(d["race"])
        if d["link_value"] is not None:
            parts.append(f"LINK-{d['link_value']}")
            parts.append(f"ATK {d['atk'] if d['atk'] is not None else '?'}")
        else:
            if d["level"] is not None:
                parts.append(f"Stufe/Rang {d['level']}")
            atk = d["atk"] if d["atk"] is not None else "?"
            dfn = d["def"] if d["def"] is not None else "?"
            parts.append(f"ATK {atk} / DEF {dfn}")
    elif d["race"]:
        parts.append(d["race"])
    return " · ".join(str(p) for p in parts)


def _md_inline(text: str) -> str:
    """Kartennamen fuer Markdown-Ueberschriften entschaerfen: '<P>' (z.B.
    'Maliss <P> Dormouse') wuerde sonst als HTML-Tag verschluckt,
    Backticks oeffneten Code-Spans."""
    return (text.replace("\\", "\\\\").replace("`", "\\`")
            .replace("<", "\\<").replace(">", "\\>"))


def _md_fence(content: str) -> str:
    """Code-Fence, die laenger ist als jede Backtick-Folge im Inhalt --
    Benutzer-Schritte/-Notizen mit ``` sprengen den Block so nicht."""
    longest = max((len(m) for m in re.findall(r"`+", content)), default=0)
    return "`" * max(3, longest + 1)


def _card_md_block(
    d: Optional[sqlite3.Row], lead: str, roles: Optional[list[str]] = None,
    rulings: Optional[list[sqlite3.Row]] = None, with_text: bool = True,
) -> list[str]:
    """Markdown-Block einer Karte: Ueberschrift (lead = z.B. '3x '), Typzeile,
    optional Archetyp/Rolle, der volle Effekttext (eingerueckt) und eigene
    Rulings. with_text=False (Sammlung): nur Typzeile/Archetyp."""
    if d is None:
        return [f"### {lead}(unbekannte Karte)", ""]
    block = [f"### {lead}{_md_inline(d['name'])}", f"- Typ: {_card_meta_line(d)}"]
    if d["archetype"]:
        block.append(f"- Archetyp: {d['archetype']}")
    if roles:
        block.append("- Rolle: " + ", ".join(ROLE_LABEL.get(r, r) for r in roles))
    if not with_text:
        block.append("")
        return block
    txt = (d["text"] or "").strip()
    if txt:
        indented = txt.replace("\r\n", "\n").replace("\r", "\n").replace(
            "\n", "\n  "
        )
        block.append(f"- Effekt: {indented}")
    else:
        block.append("- Effekt: (kein Kartentext vorhanden)")
    for r in rulings or ():
        src = f" (Quelle: {_md_inline(r['source'])})" if r["source"] else ""
        text = r["text"].replace("\r\n", "\n").replace("\n", "\n  ")
        block.append(f"- Ruling: {text}{src}")
    block.append("")
    return block


def _indent(text: str, prefix: str) -> str:
    """Mehrzeiligen Text einruecken (Folgezeilen mit 'prefix')."""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\n" + prefix)


def _card_text_block(
    d: Optional[sqlite3.Row], lead: str, roles: Optional[list[str]] = None,
    rulings: Optional[list[sqlite3.Row]] = None,
) -> list[str]:
    """Text-Pendant zu _card_md_block fuer den vollstaendigen Deck-Export
    (.txt/.pdf): Name, Typzeile, Archetyp, Rolle, Effekttext, Rulings."""
    if d is None:
        return [f"{lead}(unbekannte Karte)", ""]
    block = [f"{lead}{d['name']}", f"    Typ: {_card_meta_line(d)}"]
    if d["archetype"]:
        block.append(f"    Archetyp: {d['archetype']}")
    if roles:
        block.append("    Rolle: " + ", ".join(ROLE_LABEL.get(r, r) for r in roles))
    txt = (d["text"] or "").strip()
    block.append("    Effekt: " + (_indent(txt, "      ") if txt
                                     else "(kein Kartentext vorhanden)"))
    for r in rulings or ():
        src = f" (Quelle: {r['source']})" if r["source"] else ""
        block.append(f"    Ruling: {_indent(r['text'], '      ')}{src}")
    block.append("")
    return block


# CSV fuer deutsches Excel: Semikolon, CRLF; das BOM setzt die GUI beim
# Schreiben (utf-8-sig). Zeilenumbrueche in Zellen quotet der csv-Writer.
_CARD_COLUMNS = (
    "Name", "Name (EN)", "Passcode", "Kartenklasse", "Typ", "Attribut",
    "Typ-Linie/Art", "Stufe/Rang", "Link-Wert", "ATK", "DEF", "Archetyp",
)


def _card_csv_cells(cid: int, d: Optional[sqlite3.Row]) -> list:
    if d is None:
        return ["(unbekannte Karte)", "", cid] + [""] * (len(_CARD_COLUMNS) - 3)
    is_monster = card_category(d["type"]) == "monster"

    def num(v):
        return "" if v is None else v
    return [
        d["name"], d["name_en"], cid,
        COLLECTION_CLASS_LABEL.get(collection_class(d["type"], d["frame_type"]), ""),
        d["type"] or "", d["attribute"] or "", d["race"] or "",
        num(d["level"]) if is_monster and d["link_value"] is None else "",
        num(d["link_value"]),
        num(d["atk"]) if is_monster else "",
        num(d["def"]) if is_monster and d["link_value"] is None else "",
        d["archetype"] or "",
    ]


def _to_csv(header, rows) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n",
                        quoting=csv.QUOTE_MINIMAL)
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue()


def _card_notes(card: dict) -> str:
    """Notizen aller Drucke einer Karte, verbunden."""
    return "; ".join(p["notes"].strip() for p in card["prints"]
                     if p["notes"] and p["notes"].strip())


def export_collection_text(
    db_path: str, text: Optional[str] = None, category: Optional[str] = None,
    attribute: Optional[str] = None, archetype: Optional[str] = None,
    untranslated_only: bool = False, in_text: bool = False,
    usage: Optional[str] = None,
) -> str:
    """Sammlung als lesbarer Text -- **eine Zeile je Karte** mit Gesamtmenge
    und Aufschluesselung nach Drucken, gruppiert nach Kartenklasse.
    Beruecksichtigt dieselben Filter wie die Sammlungs-Ansicht; ohne Filter
    ist es die gesamte Sammlung."""
    cards = list_collection_cards(
        db_path, text, category, attribute, archetype,
        untranslated_only=untranslated_only, in_text=in_text, usage=usage,
    )
    note = _export_filter_note(
        text, category, attribute, archetype, untranslated_only, in_text, usage
    )
    total = sum(c["quantity"] for c in cards)
    n_prints = sum(len(c["prints"]) for c in cards)
    out = [
        "Sammlung" + (f" — {note}" if note else ""),
        f"Stand: {datetime.date.today().strftime('%d.%m.%Y')}",
        f"{len(cards)} verschiedene Karten · {total} Karten gesamt · "
        f"{n_prints} Druck(e)",
    ]
    by_cat: dict[str, list[dict]] = {}
    for c in cards:
        by_cat.setdefault(c["cls"], []).append(c)
    for cat in COLLECTION_CLASS_ORDER:
        group = by_cat.get(cat)
        if not group:
            continue
        cat_total = sum(c["quantity"] for c in group)
        out += ["", f"== {COLLECTION_CLASS_LABEL[cat]} ({cat_total}) =="]
        for c in group:
            name = c["name_de"] or c["name"]
            summary = prints_summary(c["prints"])
            tail = f"  [{summary}]" if summary else ""
            notes = _card_notes(c)
            note_t = f"  ({notes})" if notes else ""
            out.append(f"  {c['quantity']}x {name}{tail}{note_t}")
    return "\n".join(out) + "\n"


def export_collection_markdown(
    db_path: str, text: Optional[str] = None, category: Optional[str] = None,
    attribute: Optional[str] = None, archetype: Optional[str] = None,
    untranslated_only: bool = False, in_text: bool = False,
    usage: Optional[str] = None,
) -> str:
    """Sammlung als Markdown-Bestandsliste: je Karte Gesamtmenge, Typzeile,
    Archetyp und Drucke -- bewusst **ohne Effekttext** (Effekttexte gibt es
    nur im Deck-Export). Gleiche Filter wie die Sammlungs-Ansicht."""
    cards = list_collection_cards(
        db_path, text, category, attribute, archetype,
        untranslated_only=untranslated_only, in_text=in_text, usage=usage,
    )
    details = _card_details(db_path, [c["card_id"] for c in cards])
    note = _export_filter_note(
        text, category, attribute, archetype, untranslated_only, in_text, usage
    )
    lines = [
        "# Yu-Gi-Oh!-Sammlung" + (f" — {note}" if note else ""),
        "",
        f"Stand: {datetime.date.today().strftime('%d.%m.%Y')} · "
        f"{len(cards)} verschiedene Karten · "
        f"{sum(c['quantity'] for c in cards)} gesamt",
        "",
        "Bestandsliste: jede Karte mit besessener Menge, Typ, Archetyp und "
        "Drucken (ohne Effekttexte).",
    ]
    by_cat: dict[str, list[dict]] = {}
    for c in cards:
        by_cat.setdefault(c["cls"], []).append(c)
    for cat in COLLECTION_CLASS_ORDER:
        group = by_cat.get(cat)
        if not group:
            continue
        lines += ["", f"## {COLLECTION_CLASS_LABEL[cat]} ({len(group)})", ""]
        for c in group:
            block = _card_md_block(details.get(c["card_id"]), f"{c['quantity']}x ",
                                   with_text=False)
            summary = prints_summary(c["prints"])
            if summary:
                block.insert(-1, f"- Drucke: {_md_inline(summary)}")
            lines += block
    return "\n".join(lines) + "\n"


def export_collection_csv(
    db_path: str, text: Optional[str] = None, category: Optional[str] = None,
    attribute: Optional[str] = None, archetype: Optional[str] = None,
    untranslated_only: bool = False, in_text: bool = False,
    usage: Optional[str] = None,
) -> str:
    """Sammlung als CSV (Semikolon, fuer Excel): **eine Zeile je Karte**
    mit Gesamtmenge, Kartendaten, Drucken (Aufschluesselung) und Notizen --
    ohne Effekttext. Gleiche Filter wie die Sammlungs-Ansicht."""
    cards = list_collection_cards(
        db_path, text, category, attribute, archetype,
        untranslated_only=untranslated_only, in_text=in_text, usage=usage,
    )
    details = _card_details(db_path, [c["card_id"] for c in cards])
    header = ("Anzahl",) + _CARD_COLUMNS + ("Drucke", "Notizen")
    return _to_csv(header, [
        [c["quantity"]] + _card_csv_cells(c["card_id"], details.get(c["card_id"]))
        + [prints_summary(c["prints"]), _card_notes(c)]
        for c in cards
    ])


def _deck_name(db_path: str, deck_id: int) -> str:
    with _conn(db_path) as conn:
        deck = conn.execute(
            "SELECT name FROM decks WHERE deck_id = ?", (deck_id,)
        ).fetchone()
    if deck is None:
        raise ValueError(f"Deck {deck_id} nicht gefunden.")
    return deck["name"]


def _deck_role_map(db_path: str, deck_id: int) -> dict[int, list[str]]:
    """{card_id: [Rollen]} aus den Kombos (Reihenfolge wie COMBO_ROLES)."""
    role_map: dict[int, list[str]] = {}
    for role, cards in deck_role_summary(db_path, deck_id).items():
        for c in cards:
            role_map.setdefault(c["card_id"], []).append(role)
    return {cid: sorted(rs, key=COMBO_ROLES.index) for cid, rs in role_map.items()}


_DECK_ZONES = (("main", "Main Deck"), ("extra", "Extra Deck"), ("side", "Side Deck"))


def _side_plan_summaries(db_path: str, deck_id: int) -> list[dict]:
    """Side-Plaene fuer den Export: [{'name', 'notes', 'n_in', 'n_out',
    'ins': 'nx A, ...', 'outs': ..., 'warnings': [...]}]."""
    plans = list_side_plans(db_path, deck_id)
    ids = set()
    cards_by_plan = {}
    for plan in plans:
        cards = side_plan_cards(db_path, plan["plan_id"])
        cards_by_plan[plan["plan_id"]] = cards
        ids |= set(cards["in"]) | set(cards["out"])
    details = _card_details(db_path, sorted(ids))

    def listing(cards: dict[int, int]) -> str:
        names = sorted(
            ((details[c]["name"] if c in details else str(c), n)
             for c, n in cards.items()),
            key=lambda x: (name_sort_key(x[0]), x[0]))
        return ", ".join(f"{n}x {name}" for name, n in names) or "—"

    return [{
        "name": plan["name"], "notes": plan["notes"] or "",
        "n_in": plan["n_in"], "n_out": plan["n_out"],
        "ins": listing(cards_by_plan[plan["plan_id"]]["in"]),
        "outs": listing(cards_by_plan[plan["plan_id"]]["out"]),
        "warnings": side_plan_check(db_path, plan["plan_id"]),
    } for plan in plans]


def _deck_notes_text(db_path: str, deck_id: int) -> list[str]:
    """Abschnitte 'Notizen' und 'Side-Plaene' fuer den Text-Export (leer,
    wenn es beides nicht gibt)."""
    out: list[str] = []
    notes = deck_notes(db_path, deck_id)
    if notes:
        out += ["", "== Notizen ==", "", notes]
    plans = _side_plan_summaries(db_path, deck_id)
    if plans:
        out += ["", "== Side-Pläne ==", ""]
        for plan in plans:
            out.append(f"{plan['name']} (+{plan['n_in']} / −{plan['n_out']})")
            out.append(f"  rein: {plan['ins']}")
            out.append(f"  raus: {plan['outs']}")
            if plan["notes"]:
                out.append("  " + _indent(plan["notes"], "  "))
            out += [f"  ⚠ {w}" for w in plan["warnings"]]
            out.append("")
        out.pop()
    return out


def _deck_notes_markdown(db_path: str, deck_id: int) -> list[str]:
    out: list[str] = []
    notes = deck_notes(db_path, deck_id)
    if notes:
        out += ["", "## Notizen", "", notes]
    plans = _side_plan_summaries(db_path, deck_id)
    if plans:
        out += ["", "## Side-Pläne"]
        for plan in plans:
            out += ["", f"### {_md_inline(plan['name'])} "
                        f"(+{plan['n_in']} / −{plan['n_out']})", "",
                    f"- **Rein:** {_md_inline(plan['ins'])}",
                    f"- **Raus:** {_md_inline(plan['outs'])}"]
            out += [f"- ⚠ {_md_inline(w)}" for w in plan["warnings"]]
            if plan["notes"]:
                out += ["", plan["notes"]]
    return out


def export_deck_text(db_path: str, deck_id: int) -> str:
    """Deck vollstaendig als lesbarer Text (.txt/.pdf): je Zone jede Karte
    mit Menge, Typzeile, Archetyp, Kombo-Rolle, Effekttext und eigenen
    Rulings, danach Konsistenz und Kombo-Linien."""
    out = [
        f"Deck: {_deck_name(db_path, deck_id)}",
        f"Stand: {datetime.date.today().strftime('%d.%m.%Y')}",
    ]
    role_map = _deck_role_map(db_path, deck_id)
    for zone, label in _DECK_ZONES:
        rows = deck_cards(db_path, deck_id, zone)
        if not rows:
            continue
        details = _card_details(db_path, [r["card_id"] for r in rows])
        total = sum(r["quantity"] for r in rows)
        out += ["", f"== {label} ({total}) ==", ""]
        for r in rows:
            out += _card_text_block(
                details.get(r["card_id"]), f"{r['quantity']}x ",
                role_map.get(r["card_id"]),
                list_card_rulings(db_path, r["card_id"]),
            )
    out += _deck_notes_text(db_path, deck_id)
    out += ["", "=" * 60, "Konsistenz & Kombo-Linien", "=" * 60, "",
            export_deck_combos_text(db_path, deck_id).rstrip("\n")]
    return "\n".join(out) + "\n"


def export_deck_csv(db_path: str, deck_id: int) -> str:
    """Deck vollstaendig als CSV (Semikolon, fuer Excel): eine Zeile je
    Karte und Zone mit Kartendaten, Kombo-Rolle, Effekttext und eigenen
    Rulings. Kombo-Linien passen in keine Tabelle (siehe .txt/.md)."""
    _deck_name(db_path, deck_id)                  # unbekanntes Deck -> Fehler
    role_map = _deck_role_map(db_path, deck_id)
    header = ("Zone", "Anzahl") + _CARD_COLUMNS + ("Rolle", "Effekttext", "Rulings")
    out_rows = []
    for zone, label in _DECK_ZONES:
        rows = deck_cards(db_path, deck_id, zone)
        details = _card_details(db_path, [r["card_id"] for r in rows])
        for r in rows:
            d = details.get(r["card_id"])
            rulings = "\n".join(
                x["text"] + (f" (Quelle: {x['source']})" if x["source"] else "")
                for x in list_card_rulings(db_path, r["card_id"])
            )
            out_rows.append(
                [label, r["quantity"]] + _card_csv_cells(r["card_id"], d)
                + [", ".join(ROLE_LABEL.get(x, x) for x in role_map.get(r["card_id"], [])),
                   (d["text"] or "").strip() if d else "", rulings]
            )
    return _to_csv(header, out_rows)


def export_deck_markdown(db_path: str, deck_id: int) -> str:
    """Deck als KI-tauglicher Markdown-Block: alle Karten je Zone mit vollem
    Effekttext und (sofern erfasst) Kombo-Rolle, gefolgt von Konsistenz und
    Kombo-Linien -- damit eine KI das Deck ohne Nachschlagen analysiert."""
    name = _deck_name(db_path, deck_id)
    role_map = _deck_role_map(db_path, deck_id)
    lines = [
        f"# Deck: {name}",
        "",
        f"Stand: {datetime.date.today().strftime('%d.%m.%Y')}",
    ]
    for zone, label in (
        ("main", "Main Deck"), ("extra", "Extra Deck"), ("side", "Side Deck"),
    ):
        rows = deck_cards(db_path, deck_id, zone)
        if not rows:
            continue
        details = _card_details(db_path, [r["card_id"] for r in rows])
        total = sum(r["quantity"] for r in rows)
        lines += ["", f"## {label} ({total})", ""]
        for r in rows:
            lines += _card_md_block(
                details.get(r["card_id"]), f"{r['quantity']}x ",
                role_map.get(r["card_id"]),
                list_card_rulings(db_path, r["card_id"]),
            )
    # Konsistenz + Kombo-Linien aus der bestehenden Funktion (eine Quelle der
    # Wahrheit); woertlich in einen Codeblock gesetzt, damit das Textlayout
    # (== Ueberschriften, '->'-Ketten) im Markdown erhalten bleibt.
    lines += _deck_notes_markdown(db_path, deck_id)
    combo_text = export_deck_combos_text(db_path, deck_id).rstrip("\n")
    fence = _md_fence(combo_text)
    lines += ["", "## Konsistenz & Kombo-Linien", "", fence, combo_text, fence, ""]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Einkaufsliste (fehlende Karten ueber alle eigenen Decks)
# ---------------------------------------------------------------------------

def _shopping_summary(items: list[dict]) -> str:
    return (f"{len(items)} Karte(n) · {sum(i['missing'] for i in items)} "
            "fehlende Kopie(n) · Bedarf = alle eigenen Decks gleichzeitig "
            "bzw. Wunschliste")


def _shopping_items(db_path: str, deck_id: Optional[int]) -> list[dict]:
    return (shopping_list(db_path) if deck_id is None
            else deck_shopping_list(db_path, deck_id))


def _shopping_head(items: list[dict], deck_id: Optional[int], scope: str) -> str:
    if deck_id is None:
        return _shopping_summary(items)
    return (f"{len(items)} Karte(n) · {sum(i['missing'] for i in items)} "
            "fehlende Kopie(n) · Bedarf = dieses Deck (Kopien in anderen "
            "eigenen Decks binden Bestand)")


def _shopping_empty(deck_id: Optional[int]) -> str:
    return ("Es fehlt nichts — alle eigenen Decks sind aus dem Bestand baubar."
            if deck_id is None else
            "Es fehlt nichts — dieses Deck ist aus dem Bestand baubar.")


def _decks_text(item: dict) -> str:
    parts = [f"{name} {n}x" for name, n in item["decks"]]
    if item.get("wish"):
        parts.append(f"Wunschliste {item['wish']}x")
    return ", ".join(parts)


def export_shopping_list_text(db_path: str, deck_id: Optional[int] = None,
                              scope: str = "") -> str:
    """Einkaufsliste als lesbarer Text (.txt/.pdf): je Karte die Fehlmenge,
    Bedarf, Bestand und in welchen Decks sie steckt. Mit deck_id nur fuer
    dieses Deck (deck_shopping_list); 'scope' beschriftet den Titel."""
    items = _shopping_items(db_path, deck_id)
    out = ["Einkaufsliste" + (f" — {scope}" if scope else ""),
           f"Stand: {datetime.date.today().strftime('%d.%m.%Y')}",
           _shopping_head(items, deck_id, scope), ""]
    if not items:
        out.append(_shopping_empty(deck_id))
    for i in items:
        out.append(f"  {i['missing']}x {i['name']}   (benötigt {i['needed']}, "
                   f"im Bestand {i['owned']}; {_decks_text(i)})")
    return "\n".join(out) + "\n"


def export_shopping_list_markdown(db_path: str, deck_id: Optional[int] = None,
                                  scope: str = "") -> str:
    """Einkaufsliste als Markdown-Tabelle (.md); Filter wie der Text-Export."""
    items = _shopping_items(db_path, deck_id)
    lines = ["# Einkaufsliste" + (f" — {scope}" if scope else ""), "",
             f"Stand: {datetime.date.today().strftime('%d.%m.%Y')} · "
             + _shopping_head(items, deck_id, scope), ""]
    if not items:
        lines.append(_shopping_empty(deck_id))
        return "\n".join(lines) + "\n"
    lines += ["| Fehlt | Karte | Benötigt | Im Bestand | Decks |",
              "|---:|---|---:|---:|---|"]
    for i in items:
        name = _md_inline(i["name"]).replace("|", "\\|")
        decks = _md_inline(_decks_text(i)).replace("|", "\\|")
        lines.append(f"| {i['missing']} | {name} | {i['needed']} | {i['owned']} | {decks} |")
    return "\n".join(lines) + "\n"


def export_shopping_list_csv(db_path: str, deck_id: Optional[int] = None) -> str:
    """Einkaufsliste als CSV fuer Excel: Fehlmenge, Kartenspalten, Bedarf,
    Bestand und Decks; mit deck_id nur fuer dieses Deck."""
    items = _shopping_items(db_path, deck_id)
    details = _card_details(db_path, [i["card_id"] for i in items])
    header = ("Fehlt",) + _CARD_COLUMNS + ("Benötigt", "Im Bestand", "Decks")
    return _to_csv(header, [
        [i["missing"]] + _card_csv_cells(i["card_id"], details.get(i["card_id"]))
        + [i["needed"], i["owned"], _decks_text(i)]
        for i in items
    ])


# -- Fehlende Karten eines Sets ----------------------------------------------

def _set_title(db_path: str, prefix: str) -> str:
    for s in collection_set_overview(db_path):
        if s["prefix"] == prefix.strip().rstrip("-").upper():
            return f"{s['prefix']} — {s['name']} ({s['owned']}/{s['total']})"
    return prefix.strip().rstrip("-").upper()


def export_set_missing_text(db_path: str, prefix: str, by_rarity: bool = False) -> str:
    """Fehlende Karten eines Sets als lesbare Liste (Set-Nummer, Name,
    Seltenheiten) -- z. B. zum Mitnehmen beim Kartenkauf. by_rarity: je
    fehlender Seltenheit (set_missing_rarities) statt je fehlender Karte."""
    if by_rarity:
        items = set_missing_rarities(db_path, prefix)
        out = [f"Fehlende Seltenheiten: {_set_title(db_path, prefix)}",
               f"Stand: {datetime.date.today().strftime('%d.%m.%Y')} · "
               f"{len(items)} Druck(e) fehlen", ""]
        for i in items:
            own = f"  (im Bestand {i['owned']}x)" if i["owned"] else ""
            out.append(f"  {', '.join(i['codes'])}  {i['name']}  [{i['rarity']}]{own}")
        if not items:
            out.append("  (keine — alle Seltenheiten des Sets erfasst)")
        return "\n".join(out) + "\n"
    cards = set_missing_cards(db_path, prefix)
    out = [f"Fehlende Karten: {_set_title(db_path, prefix)}",
           f"Stand: {datetime.date.today().strftime('%d.%m.%Y')} · "
           f"{len(cards)} Karte(n) fehlen", ""]
    for c in cards:
        rar = f"  [{', '.join(c['rarities'])}]" if c["rarities"] else ""
        out.append(f"  {', '.join(c['codes'])}  {c['name']}{rar}")
    if not cards:
        out.append("  (keine — das Set ist vollständig)")
    return "\n".join(out) + "\n"


def export_set_missing_csv(db_path: str, prefix: str, by_rarity: bool = False) -> str:
    """Fehlende Karten eines Sets als CSV (Semikolon, fuer Excel);
    by_rarity wie export_set_missing_text."""
    if by_rarity:
        return _to_csv(
            ("Set-Nummer", "Name", "Name (EN)", "Passcode", "Seltenheit",
             "Im Bestand", "Eigene Seltenheiten im Set"),
            [[", ".join(i["codes"]), i["name"], i["name_en"], i["card_id"],
              i["rarity"], i["owned"], ", ".join(i["have"])]
             for i in set_missing_rarities(db_path, prefix)],
        )
    return _to_csv(
        ("Set-Nummer", "Name", "Name (EN)", "Passcode", "Seltenheiten"),
        [[", ".join(c["codes"]), c["name"], c["name_en"], c["card_id"],
          ", ".join(c["rarities"])] for c in set_missing_cards(db_path, prefix)],
    )


# -- Wunschliste / Ueberschuss -------------------------------------------------

def _wish_decks(item: dict) -> str:
    return ", ".join(f"{d} {n}x" for d, n in item["decks"])


def export_wishlist_text(db_path: str, deck_id: Optional[int] = None,
                         without_deck: bool = False, scope: str = "") -> str:
    """Wunschliste als lesbare Liste (.txt/.pdf); Filter wie list_wishlist,
    'scope' beschriftet ihn im Titel (z. B. 'für RDA-Mitsu')."""
    items = list_wishlist(db_path, deck_id, without_deck)
    title = "Wunschliste" + (f" — {scope}" if scope else "")
    out = [title, f"Stand: {datetime.date.today().strftime('%d.%m.%Y')} · "
           f"{len(items)} Karte(n), {sum(i['missing'] for i in items)} Kopie(n) fehlen", ""]
    if not items:
        out.append("  (leer)")
    for i in items:
        state = f"fehlt {i['missing']}" if i["missing"] else "erfüllt"
        note = f" — {i['notes']}" if i["notes"] else ""
        decks = f"; für {_wish_decks(i)}" if i["decks"] else ""
        out.append(f"  {i['quantity']}x {i['name']}   (im Bestand {i['owned']}, "
                   f"{state}{decks}){note}")
    return "\n".join(out) + "\n"


def export_wishlist_csv(db_path: str, deck_id: Optional[int] = None,
                        without_deck: bool = False) -> str:
    """Wunschliste als CSV fuer Excel (Kartenspalten wie die Sammlung);
    Filter wie list_wishlist."""
    items = list_wishlist(db_path, deck_id, without_deck)
    details = _card_details(db_path, [i["card_id"] for i in items])
    header = ("Wunsch",) + _CARD_COLUMNS + ("Im Bestand", "Fehlt", "Decks", "Notizen")
    return _to_csv(header, [
        [i["quantity"]] + _card_csv_cells(i["card_id"], details.get(i["card_id"]))
        + [i["owned"], i["missing"], _wish_decks(i), i["notes"] or ""]
        for i in items
    ])


def _surplus_reason(item: dict) -> str:
    parts = [f"{d} {n}x" for d, n in item["decks"]]
    if item["wish"]:
        parts.append(f"Wunschliste {item['wish']}x")
    return ", ".join(parts) or "in keinem Deck"


def export_surplus_text(db_path: str, keep: int = 0) -> str:
    """Ueberschuss-/Tauschliste als lesbare Liste (.txt/.pdf)."""
    items = collection_surplus(db_path, keep)
    keep_note = f" · behalten: mindestens {keep} je Karte" if keep else ""
    out = ["Überschuss / Tauschliste",
           f"Stand: {datetime.date.today().strftime('%d.%m.%Y')} · {len(items)} "
           f"Karte(n), {sum(i['surplus'] for i in items)} übrige Kopie(n){keep_note}", ""]
    if not items:
        out.append("  (kein Überschuss)")
    for i in items:
        prints = f"; Drucke: {i['prints']}" if i["prints"] else ""
        out.append(f"  {i['surplus']}x {i['name']}   (Bestand {i['owned']}; "
                   f"{_surplus_reason(i)}{prints})")
    return "\n".join(out) + "\n"


def export_surplus_csv(db_path: str, keep: int = 0) -> str:
    """Ueberschuss-/Tauschliste als CSV fuer Excel."""
    items = collection_surplus(db_path, keep)
    details = _card_details(db_path, [i["card_id"] for i in items])
    header = ("Übrig",) + _CARD_COLUMNS + ("Im Bestand", "In Decks", "Wunsch",
                                          "Decks", "Drucke")
    return _to_csv(header, [
        [i["surplus"]] + _card_csv_cells(i["card_id"], details.get(i["card_id"]))
        + [i["owned"], i["bound"], i["wish"], _surplus_reason(i), i["prints"]]
        for i in items
    ])
