"""Tab-Icons: kleine Vektorsymbole, zur Laufzeit gemalt (Blatt-Modul).

Kein Asset (gepackter Build bleibt schlank, Farben folgen dem Theme):
jedes Symbol ist eine Malfunktion auf einem 32x32-Raster. tab_icon()
liefert ein QIcon mit zwei Zustaenden -- Off gedaempft (_TEXT_DIM),
On gold (_GOLD); die Tableiste zeigt On fuer den aktiven Reiter.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from .theme import _GOLD, _TEXT_DIM

_SIZE = 32


def _search(p: QPainter) -> None:
    p.drawEllipse(QRectF(5, 5, 16, 16))
    p.drawLine(QPointF(19, 19), QPointF(27, 27))


def _collection(p: QPainter) -> None:
    # Kartenstapel: drei versetzte Karten
    for dx in (8, 4, 0):
        p.drawRoundedRect(QRectF(5 + dx, 9 - dx / 2, 14, 19), 2, 2)


def _deck(p: QPainter) -> None:
    # Faecher aus drei Karten
    for angle in (-18, 0, 18):
        p.save()
        p.translate(16, 26)
        p.rotate(angle)
        p.drawRoundedRect(QRectF(-6, -20, 12, 18), 2, 2)
        p.restore()


def _board(p: QPainter) -> None:
    # Zonenraster 3x2 mit Mittellinie
    for row, y in enumerate((5, 18)):
        for x in (4, 13, 22):
            p.drawRect(QRectF(x, y, 6, 9))
    p.drawLine(QPointF(3, 16), QPointF(29, 16))


def _combos(p: QPainter) -> None:
    # Zwei verschraenkte Kettenglieder
    p.save()
    p.translate(16, 16)
    p.rotate(-45)
    p.drawRoundedRect(QRectF(-13, -5, 15, 10), 5, 5)
    p.drawRoundedRect(QRectF(-2, -5, 15, 10), 5, 5)
    p.restore()


def _rulebook(p: QPainter) -> None:
    # Aufgeschlagenes Buch
    path = QPainterPath()
    path.moveTo(16, 9)
    path.cubicTo(12, 6, 7, 6, 3, 7)
    path.lineTo(3, 25)
    path.cubicTo(7, 24, 12, 24, 16, 27)
    path.cubicTo(20, 24, 25, 24, 29, 25)
    path.lineTo(29, 7)
    path.cubicTo(25, 6, 20, 6, 16, 9)
    p.drawPath(path)
    p.drawLine(QPointF(16, 9), QPointF(16, 27))


def _manual(p: QPainter) -> None:
    # Fragezeichen im Kreis
    p.drawEllipse(QRectF(4, 4, 24, 24))
    path = QPainterPath()
    path.moveTo(12, 13)
    path.cubicTo(12, 8, 20, 8, 20, 13)
    path.cubicTo(20, 16, 16, 16, 16, 19)
    p.drawPath(path)
    p.drawPoint(QPointF(16, 23.5))


_PAINTERS: dict[str, Callable[[QPainter], None]] = {
    "Suche": _search, "Sammlung": _collection, "Deck": _deck,
    "Spielfeld": _board, "Kombos": _combos, "Regelwerk": _rulebook,
    "Handbuch": _manual,
}

TAB_ICON_NAMES = tuple(_PAINTERS)


def _pixmap(name: str, color: str) -> QPixmap:
    pm = QPixmap(_SIZE, _SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 2.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    _PAINTERS[name](p)
    p.end()
    return pm


def tab_icon(name: str) -> QIcon:
    """Icon fuer den Tab 'name' (Tab-Titel); leeres QIcon fuer Unbekanntes."""
    if name not in _PAINTERS:
        return QIcon()
    icon = QIcon()
    dim, gold = _pixmap(name, _TEXT_DIM), _pixmap(name, _GOLD)
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
        icon.addPixmap(dim, mode, QIcon.State.Off)
        icon.addPixmap(gold, mode, QIcon.State.On)
    return icon
