"""Befehlspalette (Strg+K): ein Suchfeld ueber alle Aktionen (Blatt-Modul).

Quellen der Befehle, ohne dass Views einander importieren:
- Menueleiste (Daten, Ansicht) und alle „▾“-Menueknoepfe der Tabs
  (Deck ▾, Werkzeuge ▾, Listen ▾, Üben ▾) -- dynamisch aus den QActions
  gelesen, also immer so aktuell wie die Menues selbst;
- je View optional palette_commands() -> [(Titel, Funktion, Tooltip)] fuer
  wichtige Knoepfe ausserhalb von Menues („Neues Deck“, „Ziehen“ …);
- Tab-Wechsel („Gehe zu: Sammlung“, Strg+1…7);
- Kartennamen (ueber eine vom Hauptfenster gereichte Suchfunktion) ->
  Kartendetails.

Die Palette waehlt nur aus; ausfuehren tut der Aufrufer (run_command), damit
der modale Dialog vorher zu ist und Tests die Wahl direkt pruefen koennen.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QMenuBar, QPushButton, QTabWidget, QVBoxLayout,
)

# Aktionen mit dieser Eigenschaft erscheinen nicht in der Palette (z. B. der
# Menuepunkt, der die Palette selbst oeffnet).
HIDE_PROPERTY = "hide_in_palette"
CARD_LIMIT = 8                   # Kartentreffer je Suche
MIN_CARD_QUERY = 2               # ab so vielen Zeichen auch Karten suchen
# Folgenreiche Befehle stehen bei gleicher Trefferguete hinten -- Enter auf
# den ersten Treffer soll nie zufaellig etwas loeschen.
RISKY_WORDS = ("löschen", "entfernen", "wiederherstellen", "ersetzen", "abgeben")


@dataclass
class Command:
    """Ein ausfuehrbarer Eintrag. 'tab' = Index des Tabs, der vorher
    gezeigt wird (None: kein Wechsel); 'run' loest den Befehl aus."""
    title: str
    context: str
    run: Callable[[], None]
    tab: Optional[int] = None
    shortcut: str = ""
    tip: str = ""
    kind: str = "action"          # 'action' | 'tab' | 'card'
    keywords: str = field(default="", repr=False)

    def haystack(self) -> str:
        return f"{self.title} {self.context} {self.keywords}".casefold()


def _clean(text: str) -> str:
    """Menuetext ohne Kuerzel-Teil, &-Marken und Pfeile („Deck ▾“ -> „Deck“)."""
    text = text.split("\t", 1)[0]
    # Mnemonik-& (vor einem Zeichen) entfernen, „&&“ und „ & “ bleiben.
    text = re.sub(r"&&|&(?=\S)", lambda m: "&" if m.group() == "&&" else "", text)
    return text.replace("▾", "").strip()


def menu_commands(menu: QMenu, context: str, tab: Optional[int]) -> list[Command]:
    """Aktive Eintraege eines Menues (rekursiv, Untermenues als Kontext)."""
    out: list[Command] = []
    for action in menu.actions():
        if action.isSeparator() or not action.isVisible():
            continue
        if action.property(HIDE_PROPERTY):
            continue
        sub = action.menu()
        if sub is not None:
            out += menu_commands(sub, f"{context} › {_clean(action.text())}", tab)
            continue
        if not action.isEnabled() or not _clean(action.text()):
            continue
        title = _clean(action.text())
        if action.isCheckable():
            title += " ✓" if action.isChecked() else ""
        tip = action.toolTip()
        out.append(Command(
            title=title, context=context, run=action.trigger, tab=tab,
            shortcut=action.shortcut().toString(QKeySequence.SequenceFormat.NativeText),
            tip="" if tip == action.text() else tip))
    return out


def collect_commands(tabs: QTabWidget, menubar: Optional[QMenuBar] = None) -> list[Command]:
    """Alle Befehle: Menueleiste, „▾“-Knoepfe und palette_commands() je Tab,
    Tab-Wechsel. Reihenfolge: aktiver Tab zuerst (bei gleicher Trefferguete
    steht das Naheliegende oben)."""
    cmds: list[Command] = []
    order = [tabs.currentIndex()] + [i for i in range(tabs.count())
                                    if i != tabs.currentIndex()]
    for i in order:
        page = tabs.widget(i)
        name = tabs.tabText(i)
        extra = getattr(page, "palette_commands", None)
        if callable(extra):
            for title, fn, tip in extra():
                cmds.append(Command(title, name, fn, tab=i, tip=tip or ""))
        for btn in page.findChildren(QPushButton):
            menu = btn.menu()
            if menu is not None:
                cmds += menu_commands(menu, f"{name} › {_clean(btn.text())}", i)
    if menubar is not None:
        for action in menubar.actions():
            if action.menu() is not None and action.isVisible():
                cmds += menu_commands(action.menu(), _clean(action.text()), None)
    for i in range(tabs.count()):
        name = tabs.tabText(i)
        cmds.append(Command(
            f"Gehe zu: {name}", "Tab", lambda idx=i: tabs.setCurrentIndex(idx),
            tab=None, shortcut=f"Strg+{i + 1}", kind="tab", keywords="tab wechseln"))
    return cmds


def rank(cmds: list[Command], query: str) -> list[Command]:
    """Treffer fuer 'query': alle Woerter muessen vorkommen (Titel, Kontext,
    Stichwoerter; casefold). Titel-Anfang vor Titel-Treffer vor Kontext;
    sonst bleibt die Eingangsreihenfolge (aktiver Tab zuerst)."""
    words = query.casefold().split()
    if not words:
        return [c for c in cmds if c.kind != "card"]
    scored = []
    for pos, c in enumerate(cmds):
        hay = c.haystack()
        if not all(w in hay for w in words):
            continue
        # Tab-Befehle zaehlen mit dem Tabnamen („deck“ -> „Gehe zu: Deck“).
        title = c.title.casefold().removeprefix("gehe zu: ")
        score = 0 if title.startswith(words[0]) else 1 if all(
            w in title for w in words) else 2
        risky = any(r in title for r in RISKY_WORDS)
        scored.append((score, risky, pos, c))
    scored.sort(key=lambda t: t[:3])
    return [t[3] for t in scored]


class CommandPalette(QDialog):
    """Suchfeld + Trefferliste. Enter/Doppelklick waehlt (self.chosen),
    Pfeiltasten bewegen die Auswahl auch aus dem Suchfeld heraus. 'cards'
    liefert zu einem Suchtext [(card_id, name)] (Kartentreffer am Ende)."""

    def __init__(self, commands: list[Command], parent=None,
                 cards: Optional[Callable[[str], list[tuple[int, str]]]] = None,
                 open_card: Optional[Callable[[int], None]] = None):
        super().__init__(parent)
        self.setWindowTitle("Befehle suchen")
        self.resize(560, 440)
        self._commands = commands
        self._cards = cards
        self._open_card = open_card
        self.shown: list[Command] = []
        self.chosen: Optional[Command] = None
        v = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Befehl oder Kartenname … (z. B. „statistik“, "
                                       "„wunsch“, „ziehen“)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refilter)
        self.search.returnPressed.connect(self.accept_current)
        self.search.installEventFilter(self)
        v.addWidget(self.search)
        self.list = QListWidget()
        self.list.itemActivated.connect(lambda _it: self.accept_current())
        self.list.itemDoubleClicked.connect(lambda _it: self.accept_current())
        v.addWidget(self.list, stretch=1)
        self.hint = QLabel("Enter führt aus · ↑/↓ wählt · Esc schließt")
        self.hint.setObjectName("HintLabel")
        v.addWidget(self.hint)
        self.refilter("")
        self.search.setFocus()

    def eventFilter(self, obj, event) -> bool:
        # Pfeiltasten im Suchfeld bewegen die Auswahl der Liste.
        if obj is self.search and event.type() == event.Type.KeyPress \
                and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            row = self.list.currentRow() + step
            if 0 <= row < self.list.count():
                self.list.setCurrentRow(row)
            return True
        return super().eventFilter(obj, event)

    def _card_commands(self, query: str) -> list[Command]:
        if self._cards is None or len(query.strip()) < MIN_CARD_QUERY:
            return []
        out = []
        for card_id, name in self._cards(query.strip())[:CARD_LIMIT]:
            run = (lambda cid=card_id: self._open_card(cid)) if self._open_card \
                else (lambda: None)
            out.append(Command(name, "Karte", run, kind="card",
                               tip="Kartendetails zeigen"))
        return out

    def refilter(self, text: str) -> None:
        self.shown = rank(self._commands, text) + self._card_commands(text)
        self.list.clear()
        for c in self.shown:
            label = f"{c.title}    ·  {c.context}"
            if c.shortcut:
                label += f"    ({c.shortcut})"
            item = QListWidgetItem(label)
            if c.tip:
                item.setToolTip(c.tip)
            self.list.addItem(item)
        if self.shown:
            self.list.setCurrentRow(0)
        self.hint.setText(
            "Nichts gefunden." if text.strip() and not self.shown else
            "Enter führt aus · ↑/↓ wählt · Esc schließt")

    def titles(self) -> list[str]:
        return [c.title for c in self.shown]

    def accept_current(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.shown):
            self.chosen = self.shown[row]
            self.accept()


def run_command(tabs: QTabWidget, cmd: Command) -> None:
    """Gewaehlten Befehl ausfuehren: erst den zugehoerigen Tab zeigen (die
    Aktion wirkt auf dessen Zustand, z. B. das gewaehlte Deck), dann ausloesen."""
    if cmd.tab is not None and 0 <= cmd.tab < tabs.count():
        tabs.setCurrentIndex(cmd.tab)
    cmd.run()


def hide_in_palette(action: QAction) -> QAction:
    action.setProperty(HIDE_PROPERTY, True)
    return action
