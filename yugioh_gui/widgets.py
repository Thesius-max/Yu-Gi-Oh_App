"""Kleine, von mehreren Tabs geteilte Widgets (Blatt-Modul, keine Views).

EmptyHintList: QListWidget, das im leeren Zustand einen grauen Hinweis in
die Flaeche schreibt ("Noch keine Kombos -- ..."), statt nur einen leeren
Kasten zu zeigen. Der Hinweis ist kein Eintrag: count(), Auswahl und Tests
bleiben unberuehrt.

section_label: einheitlicher Abschnittskopf ueber Listen/Kaesten (fett,
Theme-Farbe #SectionLabel), optional mit gedaempfter Bedienungsnotiz.
Einzeilige Formular-Beschriftungen ("Deck:", "Rolle:") bleiben QLabels.

help_button / with_help: kleines „?“, das per navigation.open_manual in
den passenden Handbuch-Abschnitt springt (Tooltip sagt, wohin).

action_button: Knopf, der einer QAction folgt (Text, Tooltip, aktiv) und
sie ausloest -- so speisen Knopfleiste und Rechtsklick-Menue dieselbe
Aktionsquelle, statt Beschriftungen doppelt zu pflegen.

menu_button: Knopf mit Aufklappmenue ("Deck ▾"), Menue mit dem Knopf als
Eltern (Aktionen per findChildren auffindbar).

BarChart: waagerechte Balken (Beschriftung | Balken | Zahl) per QPainter,
Farben aus den Theme-Tokens -- fuer die Deck-Statistik, ohne Chart-Paket.

StepList: Schrittliste einer Kombo mit aktuellem Schritt (gold, fett),
erledigten (normal) und kommenden (gedaempft) -- geteilt vom
Durchspielen-Dialog (Kombos) und dem Kombo-Begleiter (Spielfeld).
"""

from __future__ import annotations

import html

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QAction, QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
    QPushButton, QSizePolicy, QToolButton, QWidget,
)

from . import navigation

from .theme import LIST_HEADER_FG, LIST_NOTE_FG, _GOLD, _HOVER, _TEXT, _TEXT_DIM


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


def header_item(text: str) -> QListWidgetItem:
    """Nicht waehlbare, fette Kopfzeile einer Liste („— Monster (22) —“).
    Eigene Farbe, weil Qt nicht waehlbare Zeilen sonst in der blassen
    Deaktiviert-Farbe malt (Kontrast unter WCAG AA)."""
    item = QListWidgetItem(text)
    item.setFlags(Qt.ItemFlag.NoItemFlags)
    font = item.font()
    font.setBold(True)
    item.setFont(font)
    item.setForeground(LIST_HEADER_FG)
    return item


def note_item(text: str) -> QListWidgetItem:
    """Nicht waehlbare Hinweiszeile einer Liste (gedaempft, aber lesbar)."""
    item = QListWidgetItem(text)
    item.setFlags(Qt.ItemFlag.NoItemFlags)
    item.setForeground(LIST_NOTE_FG)
    return item


def primary(button: QPushButton) -> QPushButton:
    """Goldene Hauptaktion eines Bereichs (hoechstens eine je Bereich; der
    Rest bleibt dezent)."""
    button.setObjectName("primary")
    return button


def help_button(topic: str) -> QToolButton:
    """„?“-Knopf: oeffnet das Handbuch an 'topic' ('Kapitel#Ueberschrift')."""
    btn = QToolButton()
    btn.setObjectName("HelpButton")
    btn.setText("?")
    btn.setCursor(Qt.CursorShape.WhatsThisCursor)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    btn.setProperty("manual_topic", topic)
    heading = topic.split("#", 1)[-1]
    btn.setToolTip(f"Was bedeuten diese Zahlen? Handbuch: „{heading}“")
    btn.clicked.connect(lambda: navigation.open_manual(topic))
    return btn


def with_help(widget: QWidget, topic: str) -> QHBoxLayout:
    """Zeile aus 'widget' (dehnt sich) und einem „?“ rechts daneben (oben
    buendig, passt auch zu mehrzeiligen Kennzahl-Labels)."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(widget, stretch=1)
    row.addWidget(help_button(topic), alignment=Qt.AlignmentFlag.AlignTop)
    return row


def action_button(action: QAction) -> QPushButton:
    """QPushButton als Spiegel von 'action': Klick loest sie aus, Text/
    Tooltip/Aktivierung folgen ihr bei jeder Aenderung."""
    btn = QPushButton()

    def sync() -> None:
        btn.setText(action.text())
        btn.setToolTip(action.toolTip())
        btn.setEnabled(action.isEnabled())

    sync()
    action.changed.connect(sync)
    btn.clicked.connect(lambda: action.trigger())
    return btn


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


class BarChart(QWidget):
    """Waagerechtes Balkendiagramm: je Zeile Beschriftung, Balken (Laenge
    relativ zum groessten Wert) und Zahl. Reine Anzeige; leer zeigt es
    'empty_text'. Hoehe waechst mit der Zeilenzahl (Schrift skaliert mit)."""

    LABEL_SHARE = 0.42          # Anteil der Breite fuer die Beschriftung

    def __init__(self, empty_text: str = "—", parent=None):
        super().__init__(parent)
        self._rows: list[tuple[str, int]] = []
        self._empty = empty_text
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Fixed)

    def set_data(self, rows) -> None:
        """rows: [(Beschriftung, Wert)] in Anzeige-Reihenfolge."""
        self._rows = [(str(label), int(n)) for label, n in rows]
        self.setToolTip("\n".join(f"{label}: {n}" for label, n in self._rows))
        self.updateGeometry()
        self.update()

    def rows(self) -> list[tuple[str, int]]:
        return list(self._rows)

    def _row_h(self) -> int:
        return self.fontMetrics().height() + 6

    def sizeHint(self) -> QSize:
        return QSize(240, self._row_h() * max(1, len(self._rows)) + 2)

    def minimumSizeHint(self) -> QSize:
        return QSize(160, self.sizeHint().height())

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fm = self.fontMetrics()
        w, rh = self.width(), self._row_h()
        if not self._rows:
            painter.setPen(QColor(_TEXT_DIM))
            painter.drawText(QRectF(0, 0, w, rh), Qt.AlignmentFlag.AlignVCenter,
                             self._empty)
            painter.end()
            return
        top = max(n for _, n in self._rows) or 1
        label_w = int(w * self.LABEL_SHARE)
        num_w = fm.horizontalAdvance(str(top)) + 8
        bar_w = max(10, w - label_w - num_w - 8)
        for i, (label, n) in enumerate(self._rows):
            y = i * rh
            painter.setPen(QColor(_TEXT))
            text = fm.elidedText(label, Qt.TextElideMode.ElideRight, label_w - 6)
            painter.drawText(QRectF(0, y, label_w - 6, rh),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                             text)
            x0 = label_w
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(_HOVER))
            painter.drawRoundedRect(QRectF(x0, y + 3, bar_w, rh - 6), 2, 2)
            painter.setBrush(QColor(_GOLD))
            painter.drawRoundedRect(
                QRectF(x0, y + 3, max(2.0, bar_w * n / top), rh - 6), 2, 2)
            painter.setPen(QColor(_TEXT_DIM))
            painter.drawText(QRectF(x0 + bar_w + 6, y, num_w, rh),
                             Qt.AlignmentFlag.AlignVCenter, str(n))
        painter.end()
