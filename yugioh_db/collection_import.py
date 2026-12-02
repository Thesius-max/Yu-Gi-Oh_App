"""Sammlung aus einer CSV-Datei einlesen (Rueckweg zum CSV-Export).

Erkannt werden Spalten ueber ihre Kopfzeile (deutsch oder englisch, Gross/
klein egal): Anzahl, Passcode, Name, Set, Sprache, Seltenheit, Edition,
Zustand, Notizen -- und die Spalte 'Drucke' des eigenen Exports
('2× RA01-DE008 (DE, ScR) · 1× ohne Set'), die wieder in einzelne Drucke
zerlegt wird. Trennzeichen (; , Tab) und Kodierung (UTF-8 mit/ohne BOM,
sonst Windows-1252) werden erkannt.

Ablauf in zwei Schritten: parse_collection_csv liest nur und liefert einen
Bericht (erkannte Drucke, unbekannte Zeilen) fuer die Vorschau;
import_collection_rows schreibt in EINER Transaktion -- wahlweise zur
Sammlung hinzu oder als Ersatz der ganzen Sammlung.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Optional

from .collection import (
    PRINT_LANGUAGES, RARITY_SHORT, _add_print, localize_set_code,
)
from .schema import _conn

# Kopfzeilen-Aliase (casefold, ohne Leerraum an den Raendern).
_COLUMN_ALIASES = {
    "quantity": ("anzahl", "menge", "anz", "anz.", "quantity", "qty", "count",
                 "amount", "stück", "stueck"),
    "passcode": ("passcode", "id", "card id", "cardid", "card_id", "password",
                 "kartennummer"),
    "name": ("name", "kartenname", "name (de)", "card name", "card", "karte"),
    "name_en": ("name (en)", "name_en", "englischer name", "english name"),
    "set_code": ("set", "set code", "set-code", "set_code", "set-nr.", "set-nr",
                 "setnummer", "set number", "set-nummer"),
    "language": ("sprache", "language", "lang"),
    "rarity": ("seltenheit", "rarity"),
    "edition": ("edition",),
    "condition": ("zustand", "condition"),
    "notes": ("notizen", "notiz", "notes", "note", "kommentar", "comment"),
    "prints": ("drucke", "prints"),
}
_LANGUAGES = {key for key, _label in PRINT_LANGUAGES}
_LANGUAGE_NAMES = {label.casefold(): key for key, label in PRINT_LANGUAGES}
_LANGUAGE_NAMES.update({"german": "DE", "english": "EN", "deutsch": "DE",
                        "englisch": "EN"})
_RARITY_BY_SHORT = {short.casefold(): name for name, short in RARITY_SHORT.items()}
_RARITY_NAMES = {name.casefold(): name for name in RARITY_SHORT}
_PRINT_RE = re.compile(r"^\s*(\d+)\s*[×xX]\s*(.+?)\s*$")


def read_collection_csv(path: str) -> str:
    """Datei als Text lesen: UTF-8 (auch mit BOM wie aus Excel), sonst
    Windows-1252."""
    with open(path, "rb") as fh:
        raw = fh.read()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _dialect(text: str):
    sample = text[:4096]
    try:
        return csv.Sniffer().sniff(sample, delimiters=";,\t")
    except csv.Error:
        class _Semicolon(csv.excel):
            delimiter = ";"
        return _Semicolon


def _map_columns(header: list[str]) -> dict[str, int]:
    """Spaltenindex je Feld (erste passende Spalte gewinnt)."""
    found: dict[str, int] = {}
    for idx, title in enumerate(header):
        key = (title or "").strip().casefold()
        for field, aliases in _COLUMN_ALIASES.items():
            if key in aliases and field not in found:
                found[field] = idx
                break
    return found


def _language(value: Optional[str]) -> Optional[str]:
    v = (value or "").strip()
    if not v:
        return None
    if v.upper() in _LANGUAGES:
        return v.upper()
    return _LANGUAGE_NAMES.get(v.casefold(), v)


def _rarity(value: Optional[str]) -> Optional[str]:
    v = (value or "").strip()
    if not v:
        return None
    return _RARITY_BY_SHORT.get(v.casefold()) or _RARITY_NAMES.get(v.casefold(), v)


def _is_rarity(token: str) -> bool:
    t = token.casefold()
    return t in _RARITY_BY_SHORT or t in _RARITY_NAMES or t.endswith(" rare")


def parse_prints_summary(text: str) -> Optional[list[dict]]:
    """Kehrwert von prints_summary: '2× RA01-DE008 (DE, ScR, 1st) · 1× ohne
    Set' -> [{'quantity', 'set_code', 'language', 'rarity', 'edition',
    'condition'}]. Nach Sprache und Seltenheit gilt die erste uebrige Angabe
    als Edition, die zweite als Zustand. None, wenn der Text nicht passt."""
    text = (text or "").strip()
    if not text:
        return None
    prints = []
    for part in text.split("·"):
        m = _PRINT_RE.match(part)
        if not m:
            return None
        label = m.group(2)
        details: list[str] = []
        if label.endswith(")") and " (" in label:
            label, inner = label[:-1].split(" (", 1)
            details = [d.strip() for d in inner.split(",") if d.strip()]
        entry = {"quantity": int(m.group(1)),
                 "set_code": None if label.strip() == "ohne Set" else label.strip(),
                 "language": None, "rarity": None, "edition": None,
                 "condition": None}
        rest = []
        for d in details:
            if d.upper() in _LANGUAGES and entry["language"] is None:
                entry["language"] = d.upper()
            elif _is_rarity(d) and entry["rarity"] is None:
                entry["rarity"] = _rarity(d)
            else:
                rest.append(d)
        if rest:
            entry["edition"] = rest[0]
        if len(rest) > 1:
            entry["condition"] = rest[1]
        prints.append(entry)
    return prints


def _quantity(value: Optional[str]) -> Optional[int]:
    v = (value or "").strip()
    if not v:
        return 1
    v = v.rstrip("xX× ")
    if not (v.isascii() and v.isdigit()):
        return None
    return int(v)


def parse_collection_csv(db_path: str, text: str) -> dict:
    """CSV-Text lesen und Karten zuordnen (nur lesen). Rueckgabe:
    {'prints': [{'card_id', 'name', 'quantity', 'set_code', 'language',
    'rarity', 'edition', 'condition', 'notes'}], 'unknown': [(zeile, text)],
    'invalid': [(zeile, text)], 'columns': [erkannte Felder], 'cards',
    'copies'}. Zuordnung: Passcode, sonst deutscher oder englischer Name
    (Gross/klein egal). ValueError ohne erkennbare Kopfzeile."""
    rows = list(csv.reader(io.StringIO(text), _dialect(text)))
    rows = [r for r in rows if any((c or "").strip() for c in r)]
    if not rows:
        raise ValueError("Die Datei ist leer.")
    cols = _map_columns(rows[0])
    if "passcode" not in cols and "name" not in cols and "name_en" not in cols:
        raise ValueError(
            "Keine Spalte für die Karte gefunden — erwartet wird eine Kopfzeile "
            "mit „Passcode“ oder „Name“.")

    with _conn(db_path) as conn:
        names: dict[str, int] = {}
        known_ids: dict[int, str] = {}
        for r in conn.execute("SELECT id, name, name_de FROM cards"):
            known_ids[r["id"]] = r["name_de"] or r["name"]
            for n in (r["name"], r["name_de"]):
                if n:
                    names.setdefault(n.strip().casefold(), r["id"])

    def cell(row, field):
        idx = cols.get(field)
        return row[idx].strip() if idx is not None and idx < len(row) else ""

    report = {"prints": [], "unknown": [], "invalid": [],
              "columns": sorted(cols, key=list(_COLUMN_ALIASES).index)}
    for line_no, row in enumerate(rows[1:], start=2):
        shown = "; ".join(c.strip() for c in row if c and c.strip())
        card_id = None
        code = cell(row, "passcode")
        if code.isascii() and code.isdigit() and int(code) in known_ids:
            card_id = int(code)
        for field in ("name", "name_en"):
            if card_id is None and cell(row, field):
                card_id = names.get(cell(row, field).casefold())
        if card_id is None:
            report["unknown"].append((line_no, shown))
            continue
        qty = _quantity(cell(row, "quantity"))
        if qty is None or qty <= 0:
            report["invalid"].append((line_no, shown))
            continue
        notes = cell(row, "notes") or None
        prints = parse_prints_summary(cell(row, "prints"))
        if prints is None or sum(p["quantity"] for p in prints) != qty:
            language = _language(cell(row, "language"))
            set_code = cell(row, "set_code") or None
            if set_code and language in _LANGUAGES:
                set_code = localize_set_code(set_code.upper(), language)
            prints = [{"quantity": qty, "set_code": set_code,
                       "language": language,
                       "rarity": _rarity(cell(row, "rarity")),
                       "edition": cell(row, "edition") or None,
                       "condition": cell(row, "condition") or None}]
        for i, p in enumerate(prints):
            report["prints"].append({
                **p, "card_id": card_id, "name": known_ids[card_id],
                # Notizen der Karte am ersten Druck (der Export verbindet sie).
                "notes": notes if i == 0 else None,
            })
    report["cards"] = len({p["card_id"] for p in report["prints"]})
    report["copies"] = sum(p["quantity"] for p in report["prints"])
    return report


def import_collection_rows(db_path: str, prints: list[dict],
                           replace: bool = False) -> int:
    """Erkannte Drucke in EINER Transaktion schreiben. replace=True leert die
    Sammlung vorher (die Aufrufer sichern die DB davor). Gleiche Drucke
    werden wie beim Hinzufuegen zusammengefuehrt. Rueckgabe: Exemplare."""
    total = 0
    with _conn(db_path) as conn:
        try:
            if replace:
                conn.execute("DELETE FROM collection")
            for p in prints:
                _add_print(conn, p["card_id"], int(p["quantity"]),
                           set_code=p.get("set_code"), edition=p.get("edition"),
                           condition=p.get("condition"),
                           language=p.get("language"), notes=p.get("notes"),
                           rarity=p.get("rarity"))
                total += int(p["quantity"])
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return total
