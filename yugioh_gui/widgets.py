"""Kleine, von mehreren Tabs geteilte Widgets (Blatt-Modul, keine Views).

EmptyHintList: QListWidget, das im leeren Zustand einen grauen Hinweis in
die Flaeche schreibt ("Noch keine Kombos -- ..."), statt nur einen leeren
Kasten zu zeigen. Der Hinweis ist kein Eintrag: count(), Auswahl und Tests
bleiben unberuehrt.

section_label: einheitlicher Abschnittskopf ueber Listen/Kaesten (fett,
Theme-Farbe #SectionLabel), optional mit gedaempfter Bedienungsnotiz.
Einzeilige Formular-Beschriftungen ("Deck:", "Rolle:") bleiben QLabels.

menu_button: Knopf mit Aufklappmenue ("Deck ▾"), Menue mit dem Knopf als
Eltern (Aktionen per findChildren auffindbar).

StepList: Schrittliste einer Kombo mit aktuellem Schritt (gold, fett),
erledigten (normal) und kommenden (gedaempft) -- geteilt vom
Durchspielen-Dialog (Kombos) und dem Kombo-Begleiter (Spielfeld).
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton,
)

from .theme import _GOLD, _TEXT, _TEXT_DIM


def section_label(title: str, note: str = "") -> QLabel:
    """Abschnittskopf 'title'; 'note' (z. B. "Doppelklick öffnet die Kombo")
    steht gedaempft und nicht fett dahinter."""
    label = QLabel()
    label.setObjectName("SectionLabel")
    label.setWordWrap(True)
    set_section_text(label, title, note)
    return label


def set_section_text(label: QLabel, title: str, note: str = "") -> None:
    """Text eines section_label nachtraeglich aendern (gleiche Formatierung)."""
    if note:
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setText(f"{html.escape(title)} <span style=\"color:{_TEXT_DIM}; "
                      f"font-weight:normal\">· {html.escape(note)}</span>")
    else:
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(title)


class EmptyHintList(QListWidget):
    def __init__(self, hint: str = "", parent=None):
        super().__init__(parent)
        self._hint = hint

    def hint(self) -> str:
        return self._hint

    def set_hint(self, text: str) -> None:
        if text != self._hint:
            self._hint = text
            self.viewport().update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.count() or not self._hint:
            return
        painter = QPainter(self.viewport())
        painter.setPen(QColor(_TEXT_DIM))
        rect = self.viewport().rect().adjusted(12, 12, -12, -12)
        painter.drawText(
            rect,
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            self._hint,
        )
        painter.end()


def menu_button(text: str, entries) -> QPushButton:
    """Knopf mit Menue; entries: (Text, Slot, Tooltip) oder None (Trenner)."""
    btn = QPushButton(text)
    btn.setObjectName("MenuButton")
    menu = QMenu(btn)                    # Eltern = Knopf (Aktionen auffindbar)
    menu.setToolTipsVisible(True)
    for entry in entries:
        if entry is None:
            menu.addSeparator()
            continue
        label, slot, tip = entry
        action = menu.addAction(label)
        action.setToolTip(tip or label)
        action.triggered.connect(lambda _=False, fn=slot: fn())
    btn.setMenu(menu)
    return btn


class StepList(QListWidget):
    """Reine Anzeige der Kombo-Schritte mit hervorgehobenem aktuellem
    Schritt; Navigation macht der Besitzer (set_current)."""

    DONE = QColor(_TEXT)
    CURRENT = QColor(_GOLD)
    UPCOMING = QColor(_TEXT_DIM)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Lange Schritte umbrechen statt seitlich zu scrollen.
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._idx = 0

    def set_steps(self, steps: list[str]) -> None:
        self.clear()
        for text in steps:
            QListWidgetItem(text, self)
        self.set_current(0)

    def current(self) -> int:
        return self._idx

    def set_current(self, idx: int) -> None:
        self._idx = max(0, min(idx, self.count() - 1)) if self.count() else 0
        for i in range(self.count()):
            it = self.item(i)
            font = it.font()
            font.setBold(i == self._idx)
            it.setFont(font)
            it.setForeground(
                self.CURRENT if i == self._idx
                else self.DONE if i < self._idx
                else self.UPCOMING
            )
        if self.count():
            self.scrollToItem(self.item(self._idx))
